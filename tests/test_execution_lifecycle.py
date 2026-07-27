"""Phase-3 durable intent, outbox, worker, and recovery coverage."""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from src.agents.orchestrator import orchestrator
from src.layer2_cow import app as app_module
from src.layer2_cow.db import (
    BatchSettlementRow,
    ExecutionJobRow,
    ExecutionReceiptRow,
    ExecutionSliceRow,
    ProcessedIntentRow,
    close_db,
    get_session,
    init_db,
)
from src.layer2_cow.engine import BatchAuctionEngine
from src.layer2_cow.lifecycle import (
    IntentConflictError,
    execution_job_detail,
    inspect_intent_replay,
    lifecycle_by_trace,
    load_unsettled_intents,
    persist_batch_and_execution_jobs,
    register_verified_intent,
)
from src.layer2_cow.models import Batch, Intent, OrderSide
from src.layer3_stealth.worker import (
    DurableMockRouter,
    ExecutionWorker,
    RouterError,
    SimulatedWorkerCrash,
    noise_orders_enabled,
    validate_execution_environment,
)
from src.layer3_stealth.dispatcher import StealthDispatcher
from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    FixtureProofProvider,
    ProofRequest,
    VerificationContext,
    reset_proof_provider_cache,
)

EXPIRES = 4_102_444_800_000


@dataclass
class FakeClock:
    value: int = 2_000_000_000_000

    def now_ms(self) -> int:
        return self.value

    def advance(self, milliseconds: int) -> None:
        self.value += milliseconds


@pytest.fixture(autouse=True)
def isolated_execution_db(monkeypatch, tmp_path):
    asyncio.run(close_db())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PROOF_PROVIDER", "fixture")
    monkeypatch.setenv("EXECUTION_ROUTER", "mock")
    monkeypatch.setenv("SIMULATED_FUNDS_ONLY", "true")
    monkeypatch.setenv("ENABLE_NOISE_ORDERS", "false")
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'phase3.db').as_posix()}",
    )
    reset_proof_provider_cache()
    asyncio.run(init_db())
    while not app_module.intent_queue.empty():
        app_module.intent_queue.get_nowait()
    yield
    asyncio.run(close_db())
    reset_proof_provider_cache()


def _intent(
    provider: FixtureProofProvider,
    index: int,
    side: OrderSide = OrderSide.BUY,
    amount: float = 1.0,
    price: float = 3_000.0,
    *,
    expires_at: int = EXPIRES,
) -> Intent:
    request = ProofRequest(
        task_id=f"task-{index}",
        order_id=f"order-{index}",
        witness={"witness_version": "2.0.0"},
        witness_commitment=f"{index + 1:064x}",
        public_inputs=(index + 1, 100 + index),
        model_version=MODEL_VERSION,
        circuit_version=CIRCUIT_VERSION,
        nonce=f"nonce-{index}",
        expires_at=expires_at,
    )
    receipt = provider.prove(request)
    return Intent(
        agent_id=f"agent-{index}",
        symbol="ETH/USDT",
        side=side,
        amount=amount,
        limit_price=price,
        witness_hash=request.witness_commitment,
        task_id=request.task_id,
        trace_id=f"trace-{index}",
        order_id=request.order_id,
        nonce=request.nonce,
        model_version=request.model_version,
        circuit_version=request.circuit_version,
        proof_expires_at=request.expires_at,
        public_inputs=list(request.public_inputs),
        proof_receipt=receipt.to_dict(),
        timestamp=2_000_000_000_000,
        schema_version="1.0",
    )


async def _register(provider: FixtureProofProvider, intent: Intent) -> None:
    receipt = provider.prove(
        ProofRequest(
            task_id=intent.task_id or "",
            order_id=intent.order_id or "",
            witness=None,
            witness_commitment=intent.witness_hash,
            public_inputs=tuple(intent.public_inputs or ()),
            model_version=intent.model_version or "",
            circuit_version=intent.circuit_version or "",
            nonce=intent.nonce or "",
            expires_at=intent.proof_expires_at or 0,
        )
    )
    result = provider.verify(
        receipt,
        VerificationContext(
            task_id=intent.task_id or "",
            order_id=intent.order_id or "",
            witness_commitment=intent.witness_hash,
            public_inputs=tuple(intent.public_inputs or ()),
            model_version=intent.model_version or "",
            circuit_version=intent.circuit_version or "",
            nonce=intent.nonce or "",
            expires_at=intent.proof_expires_at or 0,
            now_ms=2_000_000_000_000,
        ),
    )
    assert result.valid
    intent.proof_receipt = receipt.to_dict()
    await register_verified_intent(intent, receipt, result, now_ms=2_000_000_000_000)


async def _create_job(
    *,
    amount: float = 1.0,
    side: OrderSide = OrderSide.BUY,
    index: int = 1,
    clock: FakeClock | None = None,
) -> tuple[str, Intent]:
    provider = FixtureProofProvider()
    intent = _intent(provider, index, side, amount)
    await _register(provider, intent)
    result = BatchAuctionEngine().run_batch(Batch(intents=[intent]))
    ids = await persist_batch_and_execution_jobs(
        result, [intent], now_ms=(clock or FakeClock()).now_ms()
    )
    return ids[0], intent


async def _counts() -> tuple[int, int, int]:
    async with get_session() as session:
        counts = []
        for model in (ProcessedIntentRow, BatchSettlementRow, ExecutionJobRow):
            result = await session.execute(select(func.count()).select_from(model))
            counts.append(int(result.scalar_one()))
        return tuple(counts)


def test_hold_creates_no_intent_or_proof(monkeypatch):
    monkeypatch.setattr(
        "src.agents.orchestrator.get_proof_provider",
        lambda: (_ for _ in ()).throw(AssertionError("provider must not be called")),
    )
    state = {"signal": "HOLD"}
    assert orchestrator(state)["final_order"] is None
    assert asyncio.run(_counts()) == (0, 0, 0)


def test_valid_fixture_intent_is_durable_and_duplicate_is_idempotent():
    async def run():
        provider = FixtureProofProvider()
        intent = _intent(provider, 10)
        first = await app_module.submit_intent(intent)
        second = await app_module.submit_intent(intent)
        assert first["queued"] is True
        assert second["idempotent_replay"] is True
        assert await _counts() == (1, 0, 0)

    asyncio.run(run())


@pytest.mark.parametrize("mutation", ["proof", "order", "expired"])
def test_invalid_proof_has_no_side_effects(mutation):
    async def run():
        provider = FixtureProofProvider()
        intent = _intent(
            provider,
            11,
            expires_at=1_700_000_000_000 if mutation == "expired" else EXPIRES,
        )
        if mutation == "proof":
            intent.proof_receipt = copy.deepcopy(intent.proof_receipt)
            intent.proof_receipt["proof"] += "tampered"
        elif mutation == "order":
            intent.order_id = "different-order"
        with pytest.raises(HTTPException) as raised:
            await app_module.submit_intent(intent)
        assert raised.value.status_code == 403
        assert await _counts() == (0, 0, 0)

    asyncio.run(run())


def test_same_id_different_payload_conflicts():
    async def run():
        provider = FixtureProofProvider()
        intent = _intent(provider, 12)
        await app_module.submit_intent(intent)
        changed = intent.model_copy(deep=True)
        changed.amount = 2.0
        with pytest.raises(HTTPException) as raised:
            await app_module.submit_intent(changed)
        assert raised.value.status_code == 409
        assert await _counts() == (1, 0, 0)

    asyncio.run(run())


def test_replay_survives_database_restart():
    async def run():
        provider = FixtureProofProvider()
        intent = _intent(provider, 13)
        await app_module.submit_intent(intent)
        receipt = provider.prove(
            ProofRequest(
                task_id=intent.task_id or "",
                order_id=intent.order_id or "",
                witness=None,
                witness_commitment=intent.witness_hash,
                public_inputs=tuple(intent.public_inputs or ()),
                model_version=intent.model_version or "",
                circuit_version=intent.circuit_version or "",
                nonce=intent.nonce or "",
                expires_at=intent.proof_expires_at or 0,
            )
        )
        await close_db()
        await init_db()
        prior = await inspect_intent_replay(intent, receipt)
        assert prior is not None and prior.created is False
        assert len(await load_unsettled_intents()) == 1

    asyncio.run(run())


def test_concurrent_duplicate_intent_lands_once():
    async def run():
        provider = FixtureProofProvider()
        intent = _intent(provider, 14)
        results = await asyncio.gather(
            app_module.submit_intent(intent),
            app_module.submit_intent(intent.model_copy(deep=True)),
        )
        assert sum(not r["idempotent_replay"] for r in results) == 1
        assert await _counts() == (1, 0, 0)

    asyncio.run(run())


def test_zero_exposure_creates_no_job_and_partial_creates_one():
    async def run():
        provider = FixtureProofProvider()
        buy = _intent(provider, 20, OrderSide.BUY, 1.0, 3_100)
        sell = _intent(provider, 21, OrderSide.SELL, 1.0, 3_000)
        balanced = BatchAuctionEngine().run_batch(Batch(intents=[buy, sell]))
        assert await persist_batch_and_execution_jobs(balanced, [buy, sell]) == []

        residual_buy = _intent(provider, 22, OrderSide.BUY, 2.0, 3_100)
        residual_sell = _intent(provider, 23, OrderSide.SELL, 1.0, 3_000)
        partial = BatchAuctionEngine().run_batch(
            Batch(intents=[residual_buy, residual_sell])
        )
        assert len(await persist_batch_and_execution_jobs(
            partial, [residual_buy, residual_sell]
        )) == 1

    asyncio.run(run())


def test_settlement_job_is_idempotent_and_atomic():
    async def run():
        provider = FixtureProofProvider()
        intent = _intent(provider, 24)
        result = BatchAuctionEngine().run_batch(Batch(intents=[intent]))
        first = await persist_batch_and_execution_jobs(result, [intent])
        second = await persist_batch_and_execution_jobs(result, [intent])
        assert first == second and len(first) == 1
        assert await _counts() == (0, 1, 1)

        failed = BatchAuctionEngine().run_batch(
            Batch(intents=[_intent(provider, 25)])
        )
        with pytest.raises(RuntimeError):
            await persist_batch_and_execution_jobs(
                failed, [], fail_after_settlement=True
            )
        assert await _counts() == (0, 1, 1)

    asyncio.run(run())


def test_tiny_exposure_is_rounded_to_zero_job():
    async def run():
        provider = FixtureProofProvider()
        tiny = _intent(provider, 26, amount=0.000000001)
        result = BatchAuctionEngine().run_batch(Batch(intents=[tiny]))
        assert await persist_batch_and_execution_jobs(result, [tiny]) == []

    asyncio.run(run())


def test_worker_plans_deterministic_slices_and_completes():
    async def run():
        clock = FakeClock()
        job_id, _ = await _create_job(clock=clock)
        outcome = await ExecutionWorker(clock=clock, num_slices=3).run_once()
        assert outcome.status == "COMPLETED"
        detail = await execution_job_detail(job_id)
        assert detail is not None
        assert len(detail["slices"]) == 3
        assert len({s["idempotency_key"] for s in detail["slices"]}) == 3
        assert all(s["status"] == "COMPLETED" for s in detail["slices"])
        assert len(detail["receipts"]) == 3

    asyncio.run(run())


def test_retry_then_success_and_partial_only_retries_failed_slice():
    async def run():
        clock = FakeClock()
        job_id, _ = await _create_job(index=31, clock=clock)
        failed_once: set[str] = set()

        def outcome(key: str, _attempt: int):
            if not failed_once:
                failed_once.add(key)
                return RouterError("ROUTER_TIMEOUT", "temporary", retryable=True)
            return None

        router = DurableMockRouter(clock=clock, outcome=outcome)
        worker = ExecutionWorker(clock=clock, router=router, retry_base_ms=100)
        first = await worker.run_once()
        assert first.status == "PARTIALLY_COMPLETED"
        detail = await execution_job_detail(job_id)
        completed_receipts = len(detail["receipts"])
        assert completed_receipts == 2
        clock.advance(100)
        second = await worker.run_once()
        assert second.status == "COMPLETED"
        detail = await execution_job_detail(job_id)
        assert len(detail["receipts"]) == 3
        assert sum(s["attempt_count"] for s in detail["slices"]) == 4

    asyncio.run(run())


def test_non_retryable_and_max_attempts_dead_letter():
    async def run():
        clock = FakeClock()
        first_job, _ = await _create_job(index=32, clock=clock)
        fatal = DurableMockRouter(
            clock=clock,
            outcome=lambda *_: RouterError(
                "UNSUPPORTED_PAIR", "unsupported", retryable=False
            ),
        )
        assert (
            await ExecutionWorker(clock=clock, router=fatal).run_once()
        ).status == "DEAD_LETTER"

        second_job, _ = await _create_job(index=33, clock=clock)
        transient = DurableMockRouter(
            clock=clock,
            outcome=lambda *_: RouterError(
                "ROUTER_TIMEOUT", "temporary", retryable=True
            ),
        )
        worker = ExecutionWorker(clock=clock, router=transient, retry_base_ms=10)
        for _ in range(3):
            result = await worker.run_once()
            clock.advance(100)
        assert result.job_id == second_job
        assert result.status == "DEAD_LETTER"
        assert (await execution_job_detail(first_job))["status"] == "DEAD_LETTER"

    asyncio.run(run())


def test_router_success_then_crash_recovers_without_duplicate_fill():
    async def run():
        clock = FakeClock()
        job_id, _ = await _create_job(index=34, clock=clock)
        crashing = ExecutionWorker(
            clock=clock, claim_ttl_ms=50, crash_after_router_receipt=True
        )
        with pytest.raises(SimulatedWorkerCrash):
            await crashing.run_once()
        detail = await execution_job_detail(job_id)
        assert len(detail["receipts"]) == 1
        assert detail["status"] == "DISPATCHING"

        clock.advance(50)
        recovered = await ExecutionWorker(clock=clock).run_once()
        assert recovered.status == "COMPLETED"
        detail = await execution_job_detail(job_id)
        assert len(detail["receipts"]) == 3

    asyncio.run(run())


def test_two_workers_cannot_claim_same_job():
    async def run():
        clock = FakeClock()
        job_id, _ = await _create_job(index=35, clock=clock)
        one, two = await asyncio.gather(
            ExecutionWorker(worker_id="one", clock=clock).process_job(job_id),
            ExecutionWorker(worker_id="two", clock=clock).process_job(job_id),
        )
        assert sum(result.claimed for result in (one, two)) == 1
        assert len((await execution_job_detail(job_id))["receipts"]) == 3

    asyncio.run(run())


def test_router_idempotency_key_content_conflict_is_rejected():
    async def run():
        clock = FakeClock()
        job_id, _ = await _create_job(index=36, clock=clock)
        await ExecutionWorker(clock=clock).run_once()
        async with get_session() as session:
            job = await session.get(ExecutionJobRow, job_id)
            slice_row = (
                await session.execute(
                    select(ExecutionSliceRow)
                    .where(ExecutionSliceRow.execution_job_id == job_id)
                    .limit(1)
                )
            ).scalars().one()
            slice_row.request_hash = "different"
            with pytest.raises(RouterError) as raised:
                await DurableMockRouter(clock=clock).execute(job, slice_row)
        assert raised.value.code == "IDEMPOTENCY_CONFLICT"
        assert raised.value.retryable is False

    asyncio.run(run())


def test_noise_and_real_router_safety_boundaries(monkeypatch):
    assert noise_orders_enabled() is False
    monkeypatch.setenv("ENABLE_NOISE_ORDERS", "true")
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="noise"):
        validate_execution_environment()
    monkeypatch.setenv("ENABLE_NOISE_ORDERS", "false")
    monkeypatch.setenv("EXECUTION_ROUTER", "uniswap")
    with pytest.raises(RuntimeError, match="mock"):
        validate_execution_environment()


@pytest.mark.parametrize("side", [OrderSide.BUY, OrderSide.SELL])
def test_complete_fixture_lifecycle_is_queryable_by_trace(side):
    async def run():
        clock = FakeClock()
        job_id, intent = await _create_job(index=40 + (side == OrderSide.SELL), side=side, clock=clock)
        assert (await ExecutionWorker(clock=clock).run_once()).status == "COMPLETED"
        lifecycle = await lifecycle_by_trace(intent.trace_id or "")
        assert lifecycle["intents"][0]["proof_digest"]
        assert lifecycle["execution_jobs"][0]["execution_job_id"] == job_id
        detail = await execution_job_detail(job_id)
        assert detail["status"] == "COMPLETED"
        assert len(detail["receipts"]) == 3
        rendered = str(lifecycle).lower()
        assert "'proof':" not in rendered
        assert "'witness':" not in rendered
        assert "signal_reason" not in rendered
        assert "private_key" not in rendered

    asyncio.run(run())


def test_pending_job_survives_worker_restart():
    async def run():
        clock = FakeClock()
        job_id, _ = await _create_job(index=50, clock=clock)
        await close_db()
        await init_db()
        result = await ExecutionWorker(worker_id="after-restart", clock=clock).run_once()
        assert result.job_id == job_id
        assert result.status == "COMPLETED"

    asyncio.run(run())


def test_two_settlements_create_distinct_execution_jobs():
    async def run():
        clock = FakeClock()
        first, _ = await _create_job(index=51, side=OrderSide.BUY, clock=clock)
        second, _ = await _create_job(index=52, side=OrderSide.SELL, clock=clock)
        assert first != second
        assert await _counts() == (2, 2, 2)

    asyncio.run(run())


def test_audit_query_endpoints_return_receipts_without_proof_body():
    async def run():
        clock = FakeClock()
        job_id, intent = await _create_job(index=53, clock=clock)
        await ExecutionWorker(clock=clock).run_once()
        lifecycle = await app_module.get_lifecycle(intent.trace_id or "")
        detail = await app_module.get_execution_job(job_id)
        settlement_jobs = await app_module.get_settlement_execution(
            detail["settlement_id"]
        )
        assert lifecycle["execution_jobs"][0]["status"] == "COMPLETED"
        assert settlement_jobs[0]["receipts"]
        rendered = str((lifecycle, detail, settlement_jobs)).lower()
        assert "'proof':" not in rendered
        assert "signal_reason" not in rendered

    asyncio.run(run())


def test_default_dispatcher_is_mock_and_does_not_load_live_router(monkeypatch):
    monkeypatch.delenv("EXECUTION_ROUTER", raising=False)
    monkeypatch.delenv("SWAP_BACKEND", raising=False)
    dispatcher = StealthDispatcher()
    assert dispatcher._backend == "mock"
    assert type(dispatcher._router).__name__ == "_MockRouter"
    assert noise_orders_enabled() is False
