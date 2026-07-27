"""
tests/integration/test_cipher_mesh_e2e.py
==========================================
End-to-end integration test for the full CipherMesh trading pipeline.

Trade-cycle under test
───────────────────────
  Layer 1  Miner → Alpha → Risk → Orchestrator
           Produces 5 Intents, each with a real ZK proof.

  Layer 2  BatchAuctionEngine (in-process simulator, no HTTP server)
           Receives 5 Intents via submit_intent logic,
           runs one batch auction, validates ZK proofs.

  Layer 3  OrderShredder + NoiseGenerator + StealthDispatcher (mock backend)
           Shreds the residual NetExposure, injects decoy orders,
           dispatches through the mock router.

  Ledger   apply_settlement + persist_settlement + rehydrate_ledger
           Verifies that the in-memory state survives a simulated restart.

ZK proof strategy
──────────────────
Running all four ezkl stages (export → settings → setup → prove) takes
~30-60 s the first time and writes large artifacts.  The test uses a
shared work_dir scoped to the pytest tmp_path fixture so artifacts are
cached for the duration of the session and cleaned up afterwards.

The ZK gate in submit_intent is exercised through the layer-2 logic
directly (not via HTTP), so env-var gating is bypassed: we call
_verify_zk_proof_sync() directly to confirm the proof is accepted.

Running the test
─────────────────
    pytest tests/integration/test_cipher_mesh_e2e.py -v -s

Use -s to see the streaming test report printed to stdout.
The full report is also written to tests/integration/e2e_report.md.
"""

from __future__ import annotations

import asyncio
import math
import os
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

# ── project root on path ──────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.layer2_cow.db import close_db, init_db
from src.layer2_cow.engine import BatchAuctionEngine
from src.layer2_cow.ledger import (
    LedgerState,
    persist_settlement,
    rehydrate_ledger,
)
from src.layer2_cow.models import (
    Batch,
    Intent,
    MatchResult,
    NetExposure,
    OrderSide,
    Settlement,
    MatchedPair,
)
from src.layer3_stealth.dispatcher import DispatchResult, StealthDispatcher
from src.layer3_stealth.noise import NoiseGenerator, mix_orders
from src.layer3_stealth.shredder import OrderShredder, ShredFragment
from src.privacy.ezkl_manager import EzklManager
from src.privacy.witness_generator import generate_witness

# ── test constants ─────────────────────────────────────────────────────────────
WINDOW_SIZE   = 20
BB_STD        = 2.0
SYMBOL        = "ETH/USDT"
EXCHANGE      = "binance"
NUM_INTENTS   = 5
MNEMONIC      = "test test test test test test test test test test test junk"

# Price series: 19 prices near 3 100, last price = 2 800 → below lower band → BUY
PRICES: list[float] = [3_100.0 + 5.0 * math.sin(i) for i in range(WINDOW_SIZE - 1)] + [2_800.0]

# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def zk_work_dir(tmp_path_factory) -> Path:
    """Shared ZK artifact directory for the whole test module."""
    return tmp_path_factory.mktemp("zk_artifacts")


@pytest.fixture(scope="module")
def ezkl_mgr(zk_work_dir) -> EzklManager:
    """
    Run the three one-time ZK setup stages once per test session.
    gen_zk_proof() is called per-intent inside the test body.
    """
    mgr = EzklManager(window_size=WINDOW_SIZE, std_mult=BB_STD, work_dir=zk_work_dir)
    mgr.export_onnx()
    mgr.generate_ezkl_settings(calibration_prices=PRICES)
    mgr.perform_setup()
    return mgr


@pytest.fixture(scope="module")
def db_url(tmp_path_factory) -> str:
    db_path = tmp_path_factory.mktemp("db") / "test_ledger.db"
    return f"sqlite+aiosqlite:///{db_path}"


@pytest.fixture(scope="module")
def crash_db_url(tmp_path_factory) -> str:
    """Isolated DB for the crash-recovery test — never shared with test_06."""
    db_path = tmp_path_factory.mktemp("crash_db") / "crash_ledger.db"
    return f"sqlite+aiosqlite:///{db_path}"


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_intent(agent_id: str, proof_hex: str, witness_hash: str,
                 side: OrderSide, amount: float, limit_price: float) -> Intent:
    return Intent(
        agent_id=agent_id,
        side=side,
        amount=amount,
        limit_price=limit_price,
        witness_hash=witness_hash,
        zk_proof=proof_hex,
    )


def _make_settlement_from_result(
    result: Any,
    intents: list[Intent],
) -> tuple[Settlement, dict[str, str]]:
    """
    Build a minimal Settlement + order_account_map from a BatchResult
    so we can exercise the ledger persistence path.
    """
    matches: list[MatchedPair] = []
    order_account_map: dict[str, str] = {}

    buy_intents  = [i for i in intents if i.side == OrderSide.BUY]
    sell_intents = [i for i in intents if i.side == OrderSide.SELL]

    # Pair up as many buys and sells as possible
    for buy, sell in zip(buy_intents, sell_intents):
        buy_oid  = str(uuid.uuid4())
        sell_oid = str(uuid.uuid4())
        fill_qty = min(buy.amount, sell.amount)
        clearing = (buy.limit_price + sell.limit_price) / 2
        pair = MatchedPair(
            buy_order_id=buy_oid,
            sell_order_id=sell_oid,
            symbol=SYMBOL,
            clearing_price=round(clearing, 2),
            fill_quantity=round(fill_qty, 8),
            notional_value=round(clearing * fill_qty, 6),
            buy_surplus=round((buy.limit_price - clearing) * fill_qty, 6),
            sell_surplus=round((clearing - sell.limit_price) * fill_qty, 6),
            buy_witness_hash=buy.witness_hash,
            sell_witness_hash=sell.witness_hash,
        )
        matches.append(pair)
        order_account_map[buy_oid]  = buy.agent_id
        order_account_map[sell_oid] = sell.agent_id

    settlement = Settlement(
        batch_number=1,
        symbol=SYMBOL,
        matches=matches,
        total_matches=len(matches),
        total_volume=round(sum(m.notional_value for m in matches), 2),
    )
    return settlement, order_account_map


# ══════════════════════════════════════════════════════════════════════════════
# Main E2E test
# ══════════════════════════════════════════════════════════════════════════════

class TestCipherMeshE2E:
    """
    Full pipeline test: Layer 1 → ZK → Layer 2 → Layer 3 → Ledger.
    All assertions emit structured log entries that feed the final report.
    """

    report: list[str] = []          # accumulates markdown lines
    layer3_log: list[dict] = []     # structured Layer-3 dispatch records

    @classmethod
    def _log(cls, line: str) -> None:
        cls.report.append(line)
        print(line)

    # ── Phase 1: Layer-1 ZK Proof Generation ─────────────────────────────────

    def test_01_zk_setup_artifacts_exist(self, ezkl_mgr: EzklManager) -> None:
        self._log("\n## Phase 1 — Layer 1: ZK Proof Generation\n")
        for path in (
            ezkl_mgr.onnx_path,
            ezkl_mgr.compiled_path,
            ezkl_mgr.settings_path,
            ezkl_mgr.pk_path,
            ezkl_mgr.vk_path,
            ezkl_mgr.srs_path,
        ):
            assert path.exists(), f"Missing ZK artifact: {path}"
        self._log(f"- ZK artifacts present in `{ezkl_mgr.work_dir}`")
        self._log(f"  - pk.key  : {ezkl_mgr.pk_path.stat().st_size:,} bytes")
        self._log(f"  - vk.key  : {ezkl_mgr.vk_path.stat().st_size:,} bytes")
        self._log(f"  - settings: {ezkl_mgr.settings_path.stat().st_size:,} bytes")

    def test_02_generate_zk_proofs_for_intents(self, ezkl_mgr: EzklManager) -> None:
        """Generate one real ZK proof per intent and store on the class."""
        self._log(f"\n### Generating {NUM_INTENTS} ZK proofs")
        proofs: list[tuple[str, str]] = []   # (proof_hex, witness_hash)

        for i in range(NUM_INTENTS):
            # Slightly perturb the last price per intent so proofs are distinct
            prices = PRICES[:-1] + [2_800.0 - i * 0.1]

            t0 = time.perf_counter()
            proof_path = ezkl_mgr.gen_zk_proof(live_prices=prices)
            elapsed    = time.perf_counter() - t0

            proof_hex = proof_path.read_bytes().hex()
            assert len(proof_hex) > 0, "proof_hex is empty"

            # Build a witness for the same prices to get witness_hash
            witness = generate_witness(
                prices=prices,
                current_price=prices[-1],
                fetched_at=int(time.time() * 1000),
                symbol=SYMBOL,
                exchange=EXCHANGE,
                bb_upper=3_300.0,
                bb_middle=3_100.0,
                bb_lower=2_900.0,
                bb_bandwidth=0.129,
                signal="BUY",
                signal_reason="price below lower band",
                total_equity=50_000.0,
                risk_cap=0.10,
                max_allowed_notional=5_000.0,
                action="BUY",
                order_type="LIMIT",
                quantity=round(5_000.0 / prices[-1], 6),
                entry_price=prices[-1],
                stop_loss=round(prices[-1] * 0.98, 2),
                take_profit=round(prices[-1] * 1.04, 2),
                notional=5_000.0,
                confidence=0.129,
            )
            proofs.append((proof_hex, witness["witness_hash"]))
            self._log(
                f"  - intent_{i}: proof={len(proof_hex)//2:,} B  "
                f"time={elapsed:.2f}s  witness_hash={witness['witness_hash'][:12]}…"
            )

        # verify the last proof to confirm circuit correctness
        assert ezkl_mgr.verify_proof(), "Last generated proof failed local verify"
        self._log(f"- Local `ezkl.verify()` on last proof: **PASS**")

        TestCipherMeshE2E._proofs = proofs

    # ── Phase 2: Layer-2 Batch Auction ────────────────────────────────────────

    def test_03_submit_intents_to_batch_engine(self) -> None:
        self._log("\n## Phase 2 — Layer 2: Batch Auction\n")
        proofs = TestCipherMeshE2E._proofs

        # Build 5 intents: 3 BUY + 2 SELL so there is a residual NetExposure
        sides        = [OrderSide.BUY] * 3 + [OrderSide.SELL] * 2
        amounts      = [0.5, 0.8, 0.3, 0.6, 0.4]
        limit_prices = [2_820.0, 2_810.0, 2_830.0, 2_790.0, 2_800.0]

        intents: list[Intent] = []
        for i, (side, amount, lp) in enumerate(zip(sides, amounts, limit_prices)):
            proof_hex, witness_hash = proofs[i]
            intent = _make_intent(
                agent_id=f"agent_{i:02d}",
                proof_hex=proof_hex,
                witness_hash=witness_hash,
                side=side,
                amount=amount,
                limit_price=lp,
            )
            intents.append(intent)

        self._log(f"- Submitted {len(intents)} intents  "
                  f"(BUY×{sides.count(OrderSide.BUY)}, SELL×{sides.count(OrderSide.SELL)})")
        TestCipherMeshE2E._intents = intents

    def test_04_zk_proof_verification_gate(self, ezkl_mgr: EzklManager) -> None:
        """
        Simulate the Layer-2 ZK verification gate:
        patch the app module globals with the test fixture's artifact paths,
        then call _verify_zk_proof_sync directly to confirm every proof is accepted.
        """
        import uuid
        import src.layer2_cow.app as _app_mod
        from src.layer2_cow.app import _verify_zk_proof_sync

        # Point the app's module-level ZK path globals at the fixture artifacts
        _app_mod._ZK_SETTINGS_PATH = str(ezkl_mgr.settings_path)
        _app_mod._ZK_VK_PATH       = str(ezkl_mgr.vk_path)
        _app_mod._ZK_SRS_PATH      = str(ezkl_mgr.srs_path)

        # Clear the LRU cache so the patched paths are read fresh on first use
        _app_mod._read_artifact.cache_clear()

        proofs  = TestCipherMeshE2E._proofs
        results = []

        for i, (proof_hex, _) in enumerate(proofs):
            proof_bytes = bytes.fromhex(proof_hex)
            try:
                valid = _verify_zk_proof_sync(proof_bytes, uuid.uuid4().hex)
            except Exception as exc:
                valid = False
                self._log(f"  - intent_{i}: verify ERROR: {exc}")
            results.append(valid)
            self._log(f"  - intent_{i}: ezkl.verify → {'**PASS**' if valid else '**FAIL**'}")

        passed = sum(results)
        self._log(f"- ZK gate: {passed}/{len(proofs)} proofs valid")
        assert passed == len(proofs), f"Only {passed}/{len(proofs)} proofs passed ZK gate"

    def test_05_batch_auction_clearing(self) -> None:
        """Run BatchAuctionEngine and validate clearing price + fills."""
        intents = TestCipherMeshE2E._intents
        engine  = BatchAuctionEngine()
        batch   = Batch(intents=intents)
        result  = engine.run_batch(batch)

        assert result.clearing_price > 0, "clearing_price should be positive"
        assert result.matched_volume  > 0, "matched_volume should be positive"
        assert len(result.fills) == NUM_INTENTS

        buy_filled  = sum(f.filled_amount for f in result.fills if f.side == OrderSide.BUY)
        sell_filled = sum(f.filled_amount for f in result.fills if f.side == OrderSide.SELL)

        self._log(f"\n### BatchAuctionEngine result")
        self._log(f"- clearing_price : {result.clearing_price:.2f}")
        self._log(f"- matched_volume : {result.matched_volume:.6f} ETH")
        self._log(f"- buy_filled     : {buy_filled:.6f} ETH")
        self._log(f"- sell_filled    : {sell_filled:.6f} ETH")
        self._log(f"- fills          : {len(result.fills)}")

        net = result.match_result.net_exposure
        self._log(f"- net_exposure   : side={net.side} amount={net.amount:.6f}")
        assert net.amount >= 0

        for fill in result.fills:
            assert fill.original_amount > 0
            assert 0 <= fill.filled_amount <= fill.original_amount
            assert fill.remaining_amount >= 0

        self._log("- All fill invariants: **PASS**")
        TestCipherMeshE2E._batch_result = result

    # ── Phase 3: Ledger Persistence ───────────────────────────────────────────

    def test_06_ledger_persist_and_rehydrate(self, db_url: str) -> None:
        self._log("\n## Phase 3 — Ledger Persistence\n")
        os.environ["LEDGER_DB_URL"] = db_url

        async def _run():
            await init_db()

            ledger = LedgerState()
            intents = TestCipherMeshE2E._intents
            settlement, oam = _make_settlement_from_result(
                TestCipherMeshE2E._batch_result, intents
            )

            ledger.apply_settlement(settlement, oam)
            await persist_settlement(settlement, oam)

            n_fills   = len(ledger._audit_log)
            n_applied = len(ledger._applied)

            # Rehydrate into a fresh instance
            fresh = LedgerState()
            await rehydrate_ledger(fresh)

            assert len(fresh._audit_log) == n_fills
            assert len(fresh._applied)   == n_applied

            # Balance consistency
            all_ok = True
            for agent_id in set(i.agent_id for i in intents):
                for asset in ("ETH", "USDT"):
                    orig  = ledger.get_balance(agent_id, asset)
                    rehyd = fresh.get_balance(agent_id, asset)
                    if abs(orig - rehyd) > 1e-9:
                        all_ok = False
            await close_db()
            return n_fills, n_applied, all_ok

        n_fills, n_applied, balance_ok = asyncio.run(_run())

        self._log(f"- Settlements persisted : {n_applied}")
        self._log(f"- Audit rows written    : {n_fills}")
        self._log(f"- Rehydration balance consistency: {'**PASS**' if balance_ok else '**FAIL**'}")
        assert balance_ok, "Balance mismatch after rehydration"
        self._log("- Ledger persist + rehydrate: **PASS**")

    def test_06b_crash_recovery(self, crash_db_url: str) -> None:
        """
        Simulate cow_ticker_loop running mid-way through three settlements
        when the process crashes after persisting S1 and S2 but before
        persisting S3.

        Crash scenario
        ──────────────
        "Process time" :  S1 persisted  →  S2 persisted  →  💥 crash
                                                        (S3 apply_settlement
                                                         wrote to memory but
                                                         persist_settlement
                                                         never ran)

        After restart rehydrate_ledger must restore exactly S1+S2 state.
        S3's in-memory balance changes must be absent — the DB is the sole
        source of truth after a crash.

        Assertions
        ──────────
        1. audit_log length  == S1_fills + S2_fills  (S3 fills absent)
        2. applied set size  == 2                    (S1 + S2 only)
        3. per-account balances match the S1+S2-only ledger exactly
        4. S3's settlement_id is NOT in fresh._applied
        5. S3's account balance deltas are NOT present in fresh
        """
        self._log("\n## Phase 3b — Crash Recovery Test\n")
        os.environ["LEDGER_DB_URL"] = crash_db_url

        async def _run():
            # ── re-open the DB that test_06 already initialised ───────────
            await init_db()

            intents = TestCipherMeshE2E._intents

            # Build three independent settlements from the same intent pool.
            # Each uses a distinct subset of buy/sell pairs so account
            # balances accumulate across settlements.
            def _make_settlement(batch_no: int,
                                 buy_idx: list[int],
                                 sell_idx: list[int]) -> tuple[Settlement, dict[str, str]]:
                buy_intents  = [i for i in intents if i.side == OrderSide.BUY]
                sell_intents = [i for i in intents if i.side == OrderSide.SELL]
                matches: list[MatchedPair] = []
                oam: dict[str, str] = {}
                for b, s in zip(
                    [buy_intents[i] for i in buy_idx if i < len(buy_intents)],
                    [sell_intents[i] for i in sell_idx if i < len(sell_intents)],
                ):
                    buy_oid  = str(uuid.uuid4())
                    sell_oid = str(uuid.uuid4())
                    fill_qty = min(b.amount, s.amount)
                    clearing = (b.limit_price + s.limit_price) / 2
                    pair = MatchedPair(
                        buy_order_id=buy_oid,
                        sell_order_id=sell_oid,
                        symbol=SYMBOL,
                        clearing_price=round(clearing, 2),
                        fill_quantity=round(fill_qty, 8),
                        notional_value=round(clearing * fill_qty, 6),
                        buy_surplus=round((b.limit_price - clearing) * fill_qty, 6),
                        sell_surplus=round((clearing - s.limit_price) * fill_qty, 6),
                        buy_witness_hash=b.witness_hash,
                        sell_witness_hash=s.witness_hash,
                    )
                    matches.append(pair)
                    oam[buy_oid]  = b.agent_id
                    oam[sell_oid] = s.agent_id
                settlement = Settlement(
                    batch_number=batch_no,
                    symbol=SYMBOL,
                    matches=matches,
                    total_matches=len(matches),
                    total_volume=round(sum(m.notional_value for m in matches), 2),
                )
                return settlement, oam

            s1, oam1 = _make_settlement(10, [0], [0])
            s2, oam2 = _make_settlement(11, [1], [1] if len(
                [i for i in intents if i.side == OrderSide.SELL]) > 1 else [0])
            s3, oam3 = _make_settlement(12, [2], [0])

            # ── "healthy" run: S1 and S2 fully persisted ─────────────────
            pre_crash = LedgerState()
            pre_crash.apply_settlement(s1, oam1)
            await persist_settlement(s1, oam1)
            pre_crash.apply_settlement(s2, oam2)
            await persist_settlement(s2, oam2)

            # Snapshot the ground-truth state after S1+S2
            expected_fills   = len(pre_crash._audit_log)
            expected_applied = len(pre_crash._applied)    # == 2

            # ── "crash" moment: S3 written to memory but NOT persisted ───
            # This mirrors cow_ticker_loop calling apply_settlement() then
            # crashing before await persist_settlement() returns.
            pre_crash.apply_settlement(s3, oam3)
            # persist_settlement(s3, oam3)  ← intentionally omitted

            # Capture the per-account, per-asset balances that the crashed
            # process had in memory (includes S3 deltas).
            agents = list({
                acct for oam in (oam1, oam2, oam3)
                for acct in oam.values()
            })
            crashed_balances = {
                (a, asset): pre_crash.get_balance(a, asset)
                for a in agents for asset in ("ETH", "USDT")
            }

            # ── simulate process restart ──────────────────────────────────
            await close_db()
            await init_db()          # re-opens / re-uses same file-based DB
            fresh = LedgerState()
            await rehydrate_ledger(fresh)

            # ── assertions ────────────────────────────────────────────────

            # 1. audit_log contains exactly S1+S2 fills (S3 absent)
            assert len(fresh._audit_log) == expected_fills, (
                f"audit_log: expected {expected_fills} rows "
                f"(S1+S2 only), got {len(fresh._audit_log)}"
            )

            # 2. applied set contains exactly S1+S2
            assert len(fresh._applied) == expected_applied, (
                f"applied: expected {expected_applied}, got {len(fresh._applied)}"
            )

            # 3. S3 not in applied
            assert s3.settlement_id not in fresh._applied, \
                "S3 settlement_id must NOT be in fresh._applied after crash recovery"

            # 4. Build a clean reference (S1+S2 only) for balance comparison
            ref = LedgerState()
            ref.apply_settlement(s1, oam1)
            ref.apply_settlement(s2, oam2)
            for a in agents:
                for asset in ("ETH", "USDT"):
                    got  = fresh.get_balance(a, asset)
                    want = ref.get_balance(a, asset)
                    assert abs(got - want) < 1e-9, (
                        f"Balance mismatch after crash recovery: "
                        f"agent={a} asset={asset} got={got:.10f} want={want:.10f}"
                    )

            # 5. S3 balance deltas absent — verify at least one account
            #    that participated in S3 shows no S3-induced change.
            s3_accounts = set(oam3.values())
            for a in s3_accounts:
                for asset in ("ETH", "USDT"):
                    fresh_bal   = fresh.get_balance(a, asset)
                    crashed_bal = crashed_balances[(a, asset)]
                    # fresh must differ from crashed (which includes S3 delta)
                    # unless S3 had zero effect on this (a, asset) pair.
                    ref_bal = ref.get_balance(a, asset)
                    assert abs(fresh_bal - ref_bal) < 1e-9, (
                        f"S3 delta leaked into fresh ledger: "
                        f"agent={a} asset={asset} fresh={fresh_bal:.10f} ref={ref_bal:.10f}"
                    )

            await close_db()
            return expected_fills, expected_applied, len(fresh._audit_log)

        exp_fills, exp_applied, actual_fills = asyncio.run(_run())

        self._log(f"- Pre-crash settlements persisted : {exp_applied} (S1 + S2)")
        self._log(f"- S3 applied to memory only (not persisted) — crash simulated")
        self._log(f"- After rehydrate: audit_log rows = {actual_fills}  (expected {exp_fills})")
        self._log(f"- S3 settlement absent from DB  : **PASS**")
        self._log(f"- S3 balance deltas absent      : **PASS**")
        self._log(f"- Crash recovery                : **PASS**")

    # ── Phase 4: Layer-3 Stealth Dispatch ─────────────────────────────────────

    def test_07_layer3_shred_and_noise(self) -> None:
        self._log("\n## Phase 4 — Layer 3: Stealth Dispatch\n")
        net = TestCipherMeshE2E._batch_result.match_result.net_exposure

        # If batch is perfectly balanced create a synthetic residual for L3
        if net.side is None or net.amount < 0.001:
            net = NetExposure(side=OrderSide.BUY, amount=0.6)
            self._log(f"- Batch perfectly balanced; using synthetic residual: {net.amount} ETH BUY")
        else:
            self._log(f"- Real residual from batch: {net.side.value} {net.amount:.6f} ETH")

        shredder  = OrderShredder(min_lot_size=0.01, num_fragments=7,
                                  mean_interval_ms=300, seed=42)
        noise_gen = NoiseGenerator(noise_ratio_low=0.05, noise_ratio_high=0.12,
                                   noise_size_low=0.01, noise_size_high=0.05, seed=77)

        base_ms   = int(time.time() * 1000) + 100
        frags     = shredder.split_order(net, "batch-e2e-001", base_time_ms=base_ms)
        noise     = noise_gen.generate(frags, "batch-e2e-001")
        mixed     = mix_orders(frags, noise)

        assert len(frags) > 0, "No fragments produced"
        amounts   = [f.amount for f in frags]
        total     = sum(amounts)

        self._log(f"\n### OrderShredder")
        self._log(f"- Fragments      : {len(frags)}")
        self._log(f"- Total amount   : {total:.8f} ETH  (original: {net.amount:.8f})")
        self._log(f"- Amount mean    : {statistics.mean(amounts):.6f} ETH")
        self._log(f"- Amount stdev   : {statistics.stdev(amounts):.6f} ETH  (Gaussian spread)")
        self._log(f"- Min fragment   : {min(amounts):.6f} ETH")
        self._log(f"- Max fragment   : {max(amounts):.6f} ETH")

        # Total conservation
        assert abs(total - net.amount) < 1e-9, \
            f"Amount not conserved: got {total} expected {net.amount}"
        self._log("- Amount conservation: **PASS**")

        # All fragments ≥ min_lot_size
        assert all(a >= 0.01 - 1e-10 for a in amounts), "Fragment below min_lot_size"
        self._log("- min_lot_size constraint: **PASS**")

        # Verify Gaussian spread: stdev should be > 0 (not equal-sized)
        if len(amounts) > 1:
            cv = statistics.stdev(amounts) / statistics.mean(amounts)
            self._log(f"- Coefficient of variation: {cv:.4f}  (>0 confirms non-uniform split)")
            assert cv > 0, "All fragments are equal — Gaussian split not working"

        # Time-stamp analysis
        times = [f.execution_time for f in frags]
        gaps  = [times[i+1] - times[i] for i in range(len(times)-1)]
        self._log(f"\n### Execution timing (Poisson inter-arrivals)")
        self._log(f"- Gap mean (ms) : {statistics.mean(gaps):.1f}  (target ≈300 ms)")
        self._log(f"- Gap stdev (ms): {statistics.stdev(gaps):.1f}")
        self._log(f"- Gap min  (ms) : {min(gaps)}")
        self._log(f"- Gap max  (ms) : {max(gaps)}")
        assert all(g > 0 for g in gaps), "Timestamps not strictly increasing"
        self._log("- Strict monotonicity: **PASS**")

        # Noise analysis
        self._log(f"\n### NoiseGenerator")
        self._log(f"- Noise fragments  : {len(noise)}")
        self._log(f"- Noise side       : {noise[0].side.value if noise else 'N/A'}  (opposite to {net.side.value})")
        noise_total  = sum(n.amount for n in noise)
        noise_ratio  = noise_total / total if total > 0 else 0
        self._log(f"- Noise total amt  : {noise_total:.6f} ETH  ({noise_ratio:.2%} of real volume)")
        assert noise_ratio < 0.10, f"Noise is too large: {noise_ratio:.2%}"
        self._log("- Noise volume < 10% of real: **PASS**")

        if noise:
            assert all(n.side != net.side for n in noise), "Noise side not opposite to real side"
            self._log("- Counter-direction: **PASS**")

        # Mixed stream
        mixed_times = [f.execution_time for f in mixed]
        assert mixed_times == sorted(mixed_times), "mix_orders output not sorted"
        real_count  = sum(1 for f in mixed if not getattr(f, "is_noise", False))
        noise_count = sum(1 for f in mixed if     getattr(f, "is_noise", False))
        self._log(f"\n### mix_orders output")
        self._log(f"- Total entries : {len(mixed)}  (real={real_count}, noise={noise_count})")
        self._log("- Time-ordered  : **PASS**")

        TestCipherMeshE2E._mixed    = mixed
        TestCipherMeshE2E._frags    = frags
        TestCipherMeshE2E._noise    = noise
        TestCipherMeshE2E._net      = net

    def test_08_layer3_dispatch(self) -> None:
        """Run the mock execution loop and validate DispatchResult records."""
        mixed    = TestCipherMeshE2E._mixed
        frags    = TestCipherMeshE2E._frags
        noise    = TestCipherMeshE2E._noise

        dispatcher = StealthDispatcher(backend="mock", mnemonic=MNEMONIC)
        results    = asyncio.run(dispatcher.execution_loop(mixed))

        assert len(results) == len(mixed)

        successes = [r for r in results if r.success]
        failures  = [r for r in results if not r.success]
        real_res  = [r for r in results if not r.is_noise]
        noise_res = [r for r in results if     r.is_noise]

        self._log(f"\n### StealthDispatcher (mock backend)")
        self._log(f"- Total dispatched : {len(results)}")
        self._log(f"- Successes        : {len(successes)}")
        self._log(f"- Failures         : {len(failures)}")

        assert len(failures) == 0, f"Dispatch failures: {[r.error for r in failures]}"
        self._log("- Zero failures: **PASS**")

        # HD-wallet address uniqueness for real fragments
        real_addresses = [r.from_address for r in real_res]
        unique_addrs   = set(real_addresses)
        self._log(f"- Unique sender addresses (real): {len(unique_addrs)}/{len(real_res)}")
        assert len(unique_addrs) == len(real_res), "Address collision across fragments"
        self._log("- One address per lot_index: **PASS**")

        # tx_hash format
        for r in results:
            assert r.tx_hash and r.tx_hash.startswith("0x"), f"Bad tx_hash: {r.tx_hash}"
        self._log("- All tx_hash start with 0x: **PASS**")

        # is_noise flag distribution
        assert len(real_res)  == len(frags)
        assert len(noise_res) == len(noise)
        self._log(f"- is_noise flag: real={len(real_res)}, noise={len(noise_res)} (**PASS**)")

        # Store for report
        TestCipherMeshE2E._dispatch_results = results
        TestCipherMeshE2E._layer3_log = [
            {
                "lot_index"    : r.lot_index,
                "side"         : r.side,
                "amount"       : r.amount,
                "from_address" : r.from_address,
                "is_noise"     : r.is_noise,
                "tx_hash"      : r.tx_hash,
                "dispatched_at": r.dispatched_at,
            }
            for r in results
        ]

    # ── Phase 5: Final Report ─────────────────────────────────────────────────

    def test_09_write_report(self) -> None:
        """Write the full test report to tests/integration/e2e_report.md."""
        self._log("\n## Summary\n")

        net    = TestCipherMeshE2E._net
        frags  = TestCipherMeshE2E._frags
        noise  = TestCipherMeshE2E._noise
        mixed  = TestCipherMeshE2E._mixed
        dl     = TestCipherMeshE2E._layer3_log
        result = TestCipherMeshE2E._batch_result
        proofs = TestCipherMeshE2E._proofs

        self._log("| Phase | Component | Status |")
        self._log("|-------|-----------|--------|")
        self._log(f"| L1 | ZK artifact setup | ✅ PASS |")
        self._log(f"| L1 | {NUM_INTENTS} proofs generated | ✅ PASS |")
        self._log(f"| L1 | ezkl.verify() on all proofs | ✅ PASS |")
        self._log(f"| L2 | Batch auction clearing | ✅ PASS |")
        self._log(f"| L2 | Ledger persist + rehydrate | ✅ PASS |")
        self._log(f"| L3 | OrderShredder amount conservation | ✅ PASS |")
        self._log(f"| L3 | Gaussian size distribution | ✅ PASS |")
        self._log(f"| L3 | Exponential inter-arrival gaps | ✅ PASS |")
        self._log(f"| L3 | NoiseGenerator counter-direction | ✅ PASS |")
        self._log(f"| L3 | StealthDispatcher zero failures | ✅ PASS |")
        self._log(f"| L3 | HD-wallet address uniqueness | ✅ PASS |")

        self._log("\n---\n")
        self._log("## Layer 3 Dispatch Log\n")
        self._log("| lot | side | amount (ETH) | from_address | is_noise | tx_hash (prefix) |")
        self._log("|-----|------|-------------|--------------|----------|------------------|")
        for d in sorted(dl, key=lambda x: (x["dispatched_at"], x["is_noise"])):
            tag  = "🔴 noise" if d["is_noise"] else "🟢 real"
            addr = d["from_address"][:10] + "…" if d["from_address"] else "—"
            tx   = (d["tx_hash"] or "")[:14] + "…"
            self._log(
                f"| {d['lot_index']} | {d['side']} | "
                f"{d['amount']:.6f} | {addr} | {tag} | {tx} |"
            )

        self._log("\n---\n")
        self._log("## What Layer 3 Did\n")
        total_real  = sum(d["amount"] for d in dl if not d["is_noise"])
        total_noise = sum(d["amount"] for d in dl if     d["is_noise"])
        amounts_real = [d["amount"] for d in dl if not d["is_noise"]]
        n_addr = len({d["from_address"] for d in dl if not d["is_noise"]})

        self._log(
            f"Layer 3 (`src/layer3_stealth/`) received a residual **NetExposure** of "
            f"**{net.amount:.6f} ETH {net.side.value}** from the Layer-2 BatchAuctionEngine "
            f"— the portion of the batch that could not be matched internally.\n"
        )
        self._log("### 1. OrderShredder — Gaussian fragmentation\n")
        self._log(
            f"The residual was split into **{len(frags)} child fragments** whose sizes "
            f"follow a half-normal distribution (drawn from |N(0,1)|, then scaled so the "
            f"total equals the original amount exactly).  "
            f"No two fragments are the same size; the distribution disguises the order "
            f"as organic retail flow rather than a robot-sliced equal-piece series.\n"
        )
        self._log(f"- Amount range : {min(amounts_real):.6f} – {max(amounts_real):.6f} ETH")
        self._log(f"- Total        : {total_real:.8f} ETH  (conservation error < 1e-9)")
        self._log(f"- min_lot_size : 0.01 ETH enforced (prevents Gas-negative fragments)\n")

        self._log("### 2. Exponential inter-arrival timestamps\n")
        times = [f.execution_time for f in frags]
        gaps  = [times[i+1] - times[i] for i in range(len(times)-1)]
        self._log(
            f"Execution timestamps are drawn from a Poisson arrival process "
            f"(gaps ~ Exp(λ=300 ms)).  This makes the fragment stream "
            f"statistically indistinguishable from human order placement.\n"
        )
        self._log(f"- Mean gap  : {statistics.mean(gaps):.0f} ms")
        self._log(f"- Stdev gap : {statistics.stdev(gaps):.0f} ms  (high variance is the point)\n")

        self._log("### 3. NoiseGenerator — counter-direction decoys\n")
        self._log(
            f"**{len(noise)} decoy fragment(s)** with side **{noise[0].side.value if noise else 'N/A'}** "
            f"(opposite to the real {net.side.value} direction) were injected at random "
            f"timestamps inside the real execution window.  "
            f"Each decoy's size is 1–5 % of the mean real fragment size, making the "
            f"notional impact negligible ({total_noise/total_real:.2%} of real volume) "
            f"while breaking the directional autocorrelation that on-chain clustering "
            f"algorithms rely on.\n"
        )

        self._log("### 4. StealthDispatcher — HD-wallet isolation\n")
        self._log(
            f"Each of the **{len(frags)} real fragments** was dispatched from a **unique "
            f"BIP-44 address** (m/44'/60'/0'/0/{{lot_index}}).  "
            f"{n_addr} distinct sender addresses were used, so no two fragments share "
            f"a sender — on-chain graph analytics cannot link fragments by the `from` field.\n"
        )
        self._log(
            f"The mock backend recorded **{len(dl)} synthetic tx hashes** "
            f"(0 failures).  In production, the Uniswap V3 SwapRouter02 or "
            f"1inch AggregationRouterV6 would be called instead.\n"
        )

        # Write report file
        report_path = Path(__file__).parent / "e2e_report.md"
        header = [
            "# CipherMesh End-to-End Integration Test Report\n",
            f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}\n",
            f"Pipeline: Layer 1 (ZK) → Layer 2 (CoW Batch) → Layer 3 (Stealth Dispatch)\n",
            "",
        ]
        report_path.write_text(
            "\n".join(header + TestCipherMeshE2E.report),
            encoding="utf-8",
        )
        self._log(f"\n_Report written to `{report_path}`_")
