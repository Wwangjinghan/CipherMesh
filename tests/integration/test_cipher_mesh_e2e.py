"""Order-independent E2E coverage using the authenticated fixture provider."""

from __future__ import annotations

import asyncio
import json
import random
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest
from fastapi import HTTPException

from src.layer2_cow import app as app_module
from src.layer2_cow.db import close_db, init_db
from src.layer2_cow.engine import BatchAuctionEngine, BatchResult
from src.layer2_cow.ledger import LedgerState, persist_settlement, rehydrate_ledger
from src.layer2_cow.models import (
    Batch,
    Intent,
    MatchedPair,
    NetExposure,
    OrderSide,
    Settlement,
)
from src.layer3_stealth.dispatcher import StealthDispatcher
from src.layer3_stealth.noise import NoiseGenerator, mix_orders
from src.layer3_stealth.shredder import OrderShredder
from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    FixtureProofProvider,
    ProofRequest,
    VerificationContext,
    reset_proof_provider_cache,
)

SYMBOL = "ETH/USDT"
MNEMONIC = "test test test test test test test test test test test junk"
FIXED_NOW_MS = 2_000_000_000_000
DISPATCH_BASE_MS = 1_600_000_000_000
EXPIRES_AT = 4_102_444_800_000


def _commitment(index: int) -> str:
    return f"{index + 1:064x}"


def _proof_request(index: int) -> ProofRequest:
    return ProofRequest(
        task_id=f"task-{index}",
        order_id=f"order-{index}",
        witness={"witness_version": "2.0.0"},
        witness_commitment=_commitment(index),
        public_inputs=(index + 1, 100 + index, 200 + index),
        model_version=MODEL_VERSION,
        circuit_version=CIRCUIT_VERSION,
        nonce=f"nonce-{index}",
        expires_at=EXPIRES_AT,
        prover_inputs={"prices": [3_000.0] * 20},
    )


def _intent(
    provider: FixtureProofProvider,
    index: int,
    side: OrderSide,
    amount: float,
    limit_price: float,
) -> Intent:
    request = _proof_request(index)
    receipt = provider.prove(request)
    return Intent(
        agent_id=f"agent-{index}",
        side=side,
        amount=amount,
        limit_price=limit_price,
        witness_hash=request.witness_commitment,
        task_id=request.task_id,
        order_id=request.order_id,
        nonce=request.nonce,
        model_version=request.model_version,
        circuit_version=request.circuit_version,
        proof_expires_at=request.expires_at,
        public_inputs=list(request.public_inputs),
        proof_receipt=receipt.to_dict(),
    )


@pytest.fixture
def fixture_provider() -> FixtureProofProvider:
    return FixtureProofProvider()


@pytest.fixture
def intent_factory(
    fixture_provider: FixtureProofProvider,
) -> Callable[[int, OrderSide, float, float], Intent]:
    return lambda index, side, amount, price: _intent(
        fixture_provider,
        index,
        side,
        amount,
        price,
    )


@pytest.fixture
def valid_intents(intent_factory) -> list[Intent]:
    sides = [OrderSide.BUY] * 3 + [OrderSide.SELL] * 2
    amounts = [0.5, 0.8, 0.3, 0.6, 0.4]
    prices = [2_820.0, 2_810.0, 2_830.0, 2_790.0, 2_800.0]
    return [
        intent_factory(index, sides[index], amounts[index], prices[index])
        for index in range(5)
    ]


@pytest.fixture
def batch_result(valid_intents: list[Intent]) -> BatchResult:
    return BatchAuctionEngine().run_batch(Batch(intents=valid_intents))


def _settlement_from(
    intents: list[Intent],
    *,
    batch_number: int = 1,
) -> tuple[Settlement, dict[str, str]]:
    matches: list[MatchedPair] = []
    order_account_map: dict[str, str] = {}
    buys = [intent for intent in intents if intent.side == OrderSide.BUY]
    sells = [intent for intent in intents if intent.side == OrderSide.SELL]
    for buy, sell in zip(buys, sells):
        buy_order_id = str(uuid.uuid4())
        sell_order_id = str(uuid.uuid4())
        fill_quantity = min(buy.amount, sell.amount)
        clearing_price = (buy.limit_price + sell.limit_price) / 2
        matches.append(
            MatchedPair(
                buy_order_id=buy_order_id,
                sell_order_id=sell_order_id,
                symbol=SYMBOL,
                clearing_price=round(clearing_price, 2),
                fill_quantity=round(fill_quantity, 8),
                notional_value=round(clearing_price * fill_quantity, 6),
                buy_surplus=round(
                    (buy.limit_price - clearing_price) * fill_quantity,
                    6,
                ),
                sell_surplus=round(
                    (clearing_price - sell.limit_price) * fill_quantity,
                    6,
                ),
                buy_witness_hash=buy.witness_hash,
                sell_witness_hash=sell.witness_hash,
            )
        )
        order_account_map[buy_order_id] = buy.agent_id
        order_account_map[sell_order_id] = sell.agent_id
    settlement = Settlement(
        batch_number=batch_number,
        symbol=SYMBOL,
        matches=matches,
        total_matches=len(matches),
        total_volume=round(sum(match.notional_value for match in matches), 2),
    )
    return settlement, order_account_map


@dataclass
class StealthBundle:
    exposure: NetExposure
    fragments: list
    noise: list
    mixed: list


@pytest.fixture
def stealth_bundle(batch_result: BatchResult) -> StealthBundle:
    exposure = batch_result.match_result.net_exposure
    if exposure.side is None or exposure.amount < 0.001:
        exposure = NetExposure(side=OrderSide.BUY, amount=0.6)
    fragments = OrderShredder(
        min_lot_size=0.01,
        num_fragments=7,
        mean_interval_ms=1,
        seed=42,
    ).split_order(
        exposure,
        "batch-e2e-001",
        base_time_ms=DISPATCH_BASE_MS,
    )
    noise = NoiseGenerator(
        noise_ratio_low=0.05,
        noise_ratio_high=0.12,
        noise_size_low=0.01,
        noise_size_high=0.05,
        seed=77,
    ).generate(fragments, "batch-e2e-001")
    return StealthBundle(
        exposure=exposure,
        fragments=fragments,
        noise=noise,
        mixed=mix_orders(fragments, noise),
    )


def test_fixture_proof_gate_accepts_bound_receipt(fixture_provider):
    request = _proof_request(0)
    receipt = fixture_provider.prove(request)
    result = fixture_provider.verify(
        receipt,
        VerificationContext.from_request(request, now_ms=FIXED_NOW_MS),
    )
    assert result.valid is True


def test_submit_intent_verifies_fixture_and_queues(monkeypatch, tmp_path):
    asyncio.run(close_db())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PROOF_PROVIDER", "fixture")
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'submit.db').as_posix()}",
    )
    reset_proof_provider_cache()
    provider = app_module.get_proof_provider()
    intent = _intent(provider, 20, OrderSide.BUY, 0.5, 2_820.0)

    while not app_module.intent_queue.empty():
        app_module.intent_queue.get_nowait()
    response = asyncio.run(app_module.submit_intent(intent))
    asyncio.run(close_db())

    assert response["queued"] is True
    assert response["proof_verified"] is True
    assert response["proof_provider"] == "fixture"


def test_submit_intent_without_proof_fails_closed():
    intent = Intent(
        agent_id="missing-proof",
        side=OrderSide.BUY,
        amount=0.5,
        limit_price=2_820.0,
        witness_hash="aa" * 32,
    )
    with pytest.raises(HTTPException) as raised:
        asyncio.run(app_module.submit_intent(intent))
    assert raised.value.status_code == 422
    assert raised.value.detail["error_code"] == "PROOF_BINDING_MISSING"


def test_batch_auction_is_independent(batch_result: BatchResult):
    assert batch_result.clearing_price > 0
    assert batch_result.matched_volume > 0
    assert batch_result.match_result.net_exposure.amount >= 0
    assert all(
        0 <= fill.filled_amount <= fill.original_amount
        for fill in batch_result.fills
    )


def test_ledger_persist_and_rehydrate_is_independent(
    tmp_path: Path,
    monkeypatch,
    valid_intents: list[Intent],
):
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{tmp_path / 'ledger.db'}",
    )

    async def _run():
        await close_db()
        await init_db()
        try:
            settlement, accounts = _settlement_from(valid_intents)
            original = LedgerState()
            original.apply_settlement(settlement, accounts)
            await persist_settlement(settlement, accounts)
            restored = LedgerState()
            await rehydrate_ledger(restored)
            assert len(restored._audit_log) == len(original._audit_log)
            assert restored._applied == original._applied
        finally:
            await close_db()

    asyncio.run(_run())


def test_crash_recovery_is_independent(
    tmp_path: Path,
    monkeypatch,
    valid_intents: list[Intent],
):
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{tmp_path / 'crash.db'}",
    )

    async def _run():
        await close_db()
        await init_db()
        try:
            first, first_accounts = _settlement_from(
                valid_intents,
                batch_number=10,
            )
            unpersisted, unpersisted_accounts = _settlement_from(
                valid_intents,
                batch_number=11,
            )
            before_crash = LedgerState()
            before_crash.apply_settlement(first, first_accounts)
            await persist_settlement(first, first_accounts)
            before_crash.apply_settlement(unpersisted, unpersisted_accounts)

            await close_db()
            await init_db()
            restored = LedgerState()
            await rehydrate_ledger(restored)
            assert first.settlement_id in restored._applied
            assert unpersisted.settlement_id not in restored._applied
        finally:
            await close_db()

    asyncio.run(_run())


def test_layer3_shred_and_noise_is_independent(stealth_bundle: StealthBundle):
    total = sum(fragment.amount for fragment in stealth_bundle.fragments)
    assert total == pytest.approx(stealth_bundle.exposure.amount, abs=1e-9)
    assert all(fragment.amount >= 0.01 - 1e-10 for fragment in stealth_bundle.fragments)
    assert [item.execution_time for item in stealth_bundle.mixed] == sorted(
        item.execution_time for item in stealth_bundle.mixed
    )
    assert all(
        item.side != stealth_bundle.exposure.side
        for item in stealth_bundle.noise
    )


def test_layer3_dispatch_is_independent(stealth_bundle: StealthBundle):
    dispatcher = StealthDispatcher(backend="mock", mnemonic=MNEMONIC)
    results = asyncio.run(dispatcher.execution_loop(stealth_bundle.mixed))
    assert len(results) == len(stealth_bundle.mixed)
    assert all(result.success for result in results)
    real_addresses = {
        result.from_address for result in results if not result.is_noise
    }
    assert len(real_addresses) == len(stealth_bundle.fragments)


def test_e2e_factories_are_order_independent(intent_factory):
    specifications = [
        (0, OrderSide.BUY, 0.5, 2_820.0),
        (1, OrderSide.SELL, 0.4, 2_790.0),
        (2, OrderSide.BUY, 0.3, 2_810.0),
    ]
    shuffled = specifications.copy()
    random.Random(20260727).shuffle(shuffled)

    def _stable_view(intent: Intent) -> tuple:
        return (
            intent.agent_id,
            intent.side.value,
            intent.amount,
            intent.limit_price,
            intent.witness_hash,
            intent.task_id,
            intent.order_id,
            intent.nonce,
            tuple(intent.public_inputs or ()),
        )

    original = sorted(
        _stable_view(intent)
        for intent in [intent_factory(*spec) for spec in specifications]
    )
    reordered = sorted(
        _stable_view(intent)
        for intent in [intent_factory(*spec) for spec in shuffled]
    )
    assert original == reordered


def test_e2e_summary_can_be_written_without_shared_state(
    tmp_path: Path,
    batch_result: BatchResult,
    stealth_bundle: StealthBundle,
):
    report = {
        "provider": "fixture",
        "matched_volume": batch_result.matched_volume,
        "net_exposure": batch_result.match_result.net_exposure.model_dump(),
        "fragments": len(stealth_bundle.fragments),
        "noise": len(stealth_bundle.noise),
    }
    report_path = tmp_path / "e2e-summary.json"
    report_path.write_text(json.dumps(report, sort_keys=True), encoding="utf-8")
    assert json.loads(report_path.read_text(encoding="utf-8")) == report
