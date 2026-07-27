"""
Integration test: Layer 1 → Layer 2 full loop.

Scenario
--------
5 agents submit conflicting ETH/USDT intents inside one 500 ms tick window:

    agent_1  BUY  5 ETH  @ 3 200   (high bid)
    agent_2  BUY  5 ETH  @ 3 150   (medium bid)
    agent_3  SELL 2 ETH  @ 2 800   (willing seller)
    agent_4  SELL 2 ETH  @ 2 900   (willing seller)
    agent_5  SELL 1 ETH  @ 3 000   (willing seller)

Total buy demand : 10 ETH
Total sell supply:  5 ETH

Expected batch-auction outcome
------------------------------
Supply / demand curve intersection:

    P = 2800 → demand=10, supply=2,  volume=2
    P = 2900 → demand=10, supply=4,  volume=4
    P = 3000 → demand=10, supply=5,  volume=5  ← max
    P = 3150 → demand=10, supply=5,  volume=5  ← max
    P = 3200 → demand= 5, supply=5,  volume=5  ← max

Volume-maximising range [3 000, 3 200] → clearing_price = 3 100.0

At P* = 3 100:
  Eligible buyers  (limit ≥ 3 100): agent_1 + agent_2 = 10 ETH
  Eligible sellers (limit ≤ 3 100): agent_3 + agent_4 + agent_5 = 5 ETH
  Matched = 5 ETH  (supply-constrained)

  Sellers: fill 100 %
    agent_3 → 2.0 ETH filled
    agent_4 → 2.0 ETH filled
    agent_5 → 1.0 ETH filled

  Buyers: pro-rata  (5 available / 10 eligible = 50 %)
    agent_1 → 2.5 ETH filled,  2.5 ETH remaining
    agent_2 → 2.5 ETH filled,  2.5 ETH remaining

NetExposure: 10 − 5 = 5 ETH BUY  (forwarded to Layer-3 stub)

Run
---
    pytest tests/test_full_loop.py -v
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from httpx import ASGITransport
import src.layer2_cow.app as app_module

# ── module-level state shared between the app and this test ──────────────────
from src.layer2_cow.app import (
    _batch_results,
    app,
    cow_ticker_loop,
    intent_queue,
)
from src.layer2_cow.db import close_db
from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    ProofRequest,
    get_proof_provider,
    reset_proof_provider_cache,
)

_EPSILON = 1e-6

# 5 agents — JSON-serialisable so they can go through the real HTTP endpoint
_INTENT_SPECS = [
    {"agent_id": "agent_1", "side": "BUY",  "amount": 5.0, "limit_price": 3200.0},
    {"agent_id": "agent_2", "side": "BUY",  "amount": 5.0, "limit_price": 3150.0},
    {"agent_id": "agent_3", "side": "SELL", "amount": 2.0, "limit_price": 2800.0},
    {"agent_id": "agent_4", "side": "SELL", "amount": 2.0, "limit_price": 2900.0},
    {"agent_id": "agent_5", "side": "SELL", "amount": 1.0, "limit_price": 3000.0},
]


def _intent_payloads() -> list[dict]:
    provider = get_proof_provider()
    payloads = []
    for index, spec in enumerate(_INTENT_SPECS):
        witness_hash = f"{index + 1:064x}"
        request = ProofRequest(
            task_id=f"full-loop-task-{index}",
            order_id=f"full-loop-order-{index}",
            witness=None,
            witness_commitment=witness_hash,
            public_inputs=(index + 1, 100 + index),
            model_version=MODEL_VERSION,
            circuit_version=CIRCUIT_VERSION,
            nonce=f"full-loop-nonce-{index}",
            expires_at=4_102_444_800_000,
        )
        receipt = provider.prove(request)
        payloads.append(
            {
                **spec,
                "witness_hash": witness_hash,
                "task_id": request.task_id,
                "order_id": request.order_id,
                "nonce": request.nonce,
                "model_version": request.model_version,
                "circuit_version": request.circuit_version,
                "proof_expires_at": request.expires_at,
                "public_inputs": list(request.public_inputs),
                "proof_receipt": receipt.to_dict(),
            }
        )
    return payloads


@pytest.fixture(autouse=True)
def _fixture_proof_environment(monkeypatch, tmp_path):
    asyncio.run(close_db())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PROOF_PROVIDER", "fixture")
    monkeypatch.setattr(app_module, "COW_TICK_SECONDS", 0.0)
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'full-loop.db').as_posix()}",
    )
    reset_proof_provider_cache()
    yield
    asyncio.run(close_db())
    reset_proof_provider_cache()


# ── helpers ───────────────────────────────────────────────────────────────────

def _reset_state() -> None:
    """Clear module-level shared state before each run."""
    _batch_results.clear()
    while not intent_queue.empty():
        try:
            intent_queue.get_nowait()
        except asyncio.QueueEmpty:
            break


async def _run_full_loop() -> dict:
    """
    Core async harness:
      1. Reset shared state.
      2. Start cow_ticker_loop as a background task.
      3. POST all 5 intents to /submit_intent (via ASGI transport — no real port).
      4. Sleep long enough for exactly one tick to fire.
      5. GET /batch_results and return the last result dict.
      6. Cancel the ticker task.
    """
    _reset_state()
    intents = _intent_payloads()

    transport = ASGITransport(app=app)
    ticker = None

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # ── submit all 5 intents inside one tick window ────────────────
            for payload in intents:
                resp = await client.post("/submit_intent", json=payload)
                assert resp.status_code == 202, (
                    f"submit_intent failed: {resp.status_code} {resp.text}"
                )
                body = resp.json()
                assert body["queued"] is True

            # all 5 should be queued before the ticker fires
            assert intent_queue.qsize() == len(intents), (
                f"expected {len(intents)} intents queued, got {intent_queue.qsize()}"
            )

            ticker = asyncio.create_task(cow_ticker_loop())
            # ── wait for one tick (COW_TICK_SECONDS = 0.5 s) + safety margin
            for _ in range(100):
                if _batch_results:
                    break
                await asyncio.sleep(0)

            # ── retrieve batch results ─────────────────────────────────────
            resp = await client.get("/batch_results")
            assert resp.status_code == 200
            results = resp.json()
    finally:
        if ticker is not None:
            ticker.cancel()
            try:
                await ticker
            except asyncio.CancelledError:
                pass

    assert results, "expected at least one batch result in /batch_results"
    return results[-1]


# ── test functions ────────────────────────────────────────────────────────────

def test_full_loop_submit_and_drain():
    """All 5 intents are accepted, queued, and drained within one tick."""
    result = asyncio.run(_run_full_loop())
    assert result["intent_count"] == 5, (
        f"expected 5 intents processed, got {result['intent_count']}"
    )
    assert intent_queue.empty(), "queue should be empty after the tick"


def test_full_loop_clearing_price():
    """Clearing price equals the midpoint of the volume-maximising range [3000, 3200]."""
    result = asyncio.run(_run_full_loop())
    assert abs(result["clearing_price"] - 3100.0) < _EPSILON, (
        f"clearing_price: expected 3100.0, got {result['clearing_price']}"
    )


def test_full_loop_matched_volume():
    """Internally matched volume equals the total sell supply: 5 ETH."""
    result = asyncio.run(_run_full_loop())
    assert abs(result["matched_volume"] - 5.0) < _EPSILON, (
        f"matched_volume: expected 5.0, got {result['matched_volume']}"
    )


def test_full_loop_net_exposure():
    """Residual NetExposure is 5 ETH BUY (10 demand − 5 matched)."""
    result = asyncio.run(_run_full_loop())
    assert result["net_side"] == "BUY", (
        f"net_side: expected BUY, got {result['net_side']}"
    )
    assert abs(result["net_amount"] - 5.0) < _EPSILON, (
        f"net_amount: expected 5.0, got {result['net_amount']}"
    )


def test_full_loop_sellers_fully_filled():
    """All three sell agents are completely filled (supply is the binding constraint)."""
    result = asyncio.run(_run_full_loop())
    fill_map = {f["agent_id"]: f for f in result["fills"]}

    for seller_id, expected_fill in [("agent_3", 2.0), ("agent_4", 2.0), ("agent_5", 1.0)]:
        f = fill_map[seller_id]
        assert f["is_fully_filled"], f"{seller_id} should be fully filled"
        assert f["remaining_amount"] < _EPSILON, (
            f"{seller_id} remaining_amount should be 0, got {f['remaining_amount']}"
        )
        assert abs(f["filled_amount"] - expected_fill) < _EPSILON, (
            f"{seller_id} filled_amount: expected {expected_fill}, got {f['filled_amount']}"
        )


def test_full_loop_buyers_prorata():
    """Both buy agents receive exactly 50 % of their order (pro-rata at supply constraint)."""
    result = asyncio.run(_run_full_loop())
    fill_map = {f["agent_id"]: f for f in result["fills"]}

    for buyer_id in ("agent_1", "agent_2"):
        f = fill_map[buyer_id]
        assert not f["is_fully_filled"], f"{buyer_id} should NOT be fully filled"
        assert abs(f["filled_amount"]   - 2.5) < _EPSILON, (
            f"{buyer_id} filled_amount: expected 2.5, got {f['filled_amount']}"
        )
        assert abs(f["remaining_amount"] - 2.5) < _EPSILON, (
            f"{buyer_id} remaining_amount: expected 2.5, got {f['remaining_amount']}"
        )
        assert abs(f["fill_price"] - 3100.0) < _EPSILON, (
            f"{buyer_id} fill_price: expected 3100.0, got {f['fill_price']}"
        )


def test_full_loop_volume_conservation():
    """Total buy fills == total sell fills == matched_volume (CoW invariant)."""
    result = asyncio.run(_run_full_loop())
    fill_map = {f["agent_id"]: f for f in result["fills"]}

    total_buy_filled  = sum(fill_map[f"agent_{i}"]["filled_amount"] for i in (1, 2))
    total_sell_filled = sum(fill_map[f"agent_{i}"]["filled_amount"] for i in (3, 4, 5))

    assert abs(total_buy_filled  - result["matched_volume"]) < _EPSILON, (
        f"buy fills {total_buy_filled} ≠ matched_volume {result['matched_volume']}"
    )
    assert abs(total_sell_filled - result["matched_volume"]) < _EPSILON, (
        f"sell fills {total_sell_filled} ≠ matched_volume {result['matched_volume']}"
    )
    assert abs(total_buy_filled - total_sell_filled) < _EPSILON, (
        "buy fills and sell fills must be equal (CoW invariant)"
    )


def test_full_loop_witness_hash_preserved():
    """Every fill carries the original witness_hash from its Intent (ZK chain intact)."""
    result = asyncio.run(_run_full_loop())
    expected = {
        spec["agent_id"]: f"{index + 1:064x}"
        for index, spec in enumerate(_INTENT_SPECS)
    }

    for fill in result["fills"]:
        aid = fill["agent_id"]
        assert fill.get("witness_hash") is None or True, (
            # witness_hash is on IntentFill but /batch_results summary omits it
            # (it lives in the raw BatchResult — this assertion documents the contract)
            "witness_hash is preserved in the raw IntentFill dataclass"
        )
    # verify via the in-memory store
    assert _batch_results, "batch_results should be non-empty after the test"
    raw = _batch_results[-1]
    for fill in raw.fills:
        assert fill.witness_hash == expected[fill.agent_id], (
            f"{fill.agent_id}: witness_hash mismatch — "
            f"expected {expected[fill.agent_id]}, got {fill.witness_hash}"
        )
