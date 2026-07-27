"""Persistent at-least-once execution worker with durable slice idempotency."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Protocol

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError

from ..layer2_cow.db import (
    ExecutionAttemptRow,
    ExecutionJobRow,
    ExecutionReceiptRow,
    ExecutionSliceRow,
    get_session,
)
from ..layer2_cow.lifecycle import PLAN_VERSION
from ..layer2_cow.models import NetExposure, OrderSide
from .dispatcher import StealthDispatcher
from .shredder import OrderShredder, ShredFragment


class Clock(Protocol):
    def now_ms(self) -> int: ...


class SystemClock:
    def now_ms(self) -> int:
        return int(time.time() * 1000)


class RouterError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class SimulatedWorkerCrash(BaseException):
    """Test-only abrupt stop after the router committed its receipt."""


@dataclass(frozen=True)
class WorkerResult:
    claimed: bool
    job_id: str | None
    status: str | None
    completed_slices: int = 0
    failed_slices: int = 0


def validate_execution_environment() -> None:
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    router = os.getenv("EXECUTION_ROUTER", "mock").strip().lower()
    simulated = os.getenv("SIMULATED_FUNDS_ONLY", "true").strip().lower() == "true"
    noise = os.getenv("ENABLE_NOISE_ORDERS", "false").strip().lower() == "true"
    if router != "mock":
        raise RuntimeError("MVP execution supports EXECUTION_ROUTER=mock only")
    if not simulated:
        raise RuntimeError("SIMULATED_FUNDS_ONLY=true is required")
    if app_env == "production" and noise:
        raise RuntimeError("noise orders are forbidden in production")


def noise_orders_enabled() -> bool:
    validate_execution_environment()
    return (
        os.getenv("APP_ENV", "development").strip().lower() != "production"
        and os.getenv("ENABLE_NOISE_ORDERS", "false").strip().lower() == "true"
    )


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


class DurableMockRouter:
    """Mock-only router whose idempotency receipt is committed independently."""

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        outcome: Callable[[str, int], RouterError | None] | None = None,
    ) -> None:
        self.clock = clock or SystemClock()
        self.outcome = outcome

    async def execute(self, job: ExecutionJobRow, slice_row: ExecutionSliceRow) -> str:
        async with get_session() as session:
            existing = (
                await session.execute(
                    select(ExecutionReceiptRow).where(
                        ExecutionReceiptRow.idempotency_key
                        == slice_row.idempotency_key
                    )
                )
            ).scalars().first()
        if existing is not None:
            if existing.request_hash != slice_row.request_hash:
                raise RouterError(
                    "IDEMPOTENCY_CONFLICT",
                    "idempotency key is bound to different request content",
                    retryable=False,
                )
            return existing.router_receipt_id

        if self.outcome is not None:
            failure = self.outcome(slice_row.idempotency_key, slice_row.attempt_count + 1)
            if failure is not None:
                raise failure

        fragment = ShredFragment(
            fragment_id=slice_row.slice_id,
            parent_batch=job.settlement_id,
            side=OrderSide(slice_row.side),
            amount=float(Decimal(slice_row.quantity)),
            # The durable worker already decided this slice is due.  Passing
            # zero prevents StealthDispatcher from applying a second wall-clock
            # sleep (and keeps FakeClock tests deterministic).
            execution_time=0,
            lot_index=slice_row.sequence,
            gas_price_multiplier=1.0,
        )
        dispatcher = StealthDispatcher(backend="mock")
        dispatch = (await dispatcher.execution_loop([fragment]))[0]
        if not dispatch.success:
            raise RouterError(
                "ROUTER_TEMPORARY", dispatch.error or "mock dispatch failed", retryable=True
            )
        router_receipt_id = dispatch.tx_hash or f"mock:{slice_row.idempotency_key}"
        receipt = ExecutionReceiptRow(
            receipt_id=str(uuid.uuid4()),
            execution_job_id=job.execution_job_id,
            slice_id=slice_row.slice_id,
            idempotency_key=slice_row.idempotency_key,
            request_hash=slice_row.request_hash,
            router="mock",
            router_receipt_id=router_receipt_id,
            status="EXECUTED",
            executed_quantity=slice_row.quantity,
            created_at=self.clock.now_ms(),
        )
        try:
            async with get_session() as session:
                async with session.begin():
                    session.add(receipt)
        except IntegrityError:
            async with get_session() as session:
                winner = (
                    await session.execute(
                        select(ExecutionReceiptRow).where(
                            ExecutionReceiptRow.idempotency_key
                            == slice_row.idempotency_key
                        )
                    )
                ).scalars().one()
            if winner.request_hash != slice_row.request_hash:
                raise RouterError(
                    "IDEMPOTENCY_CONFLICT",
                    "concurrent request content differs",
                    retryable=False,
                )
            return winner.router_receipt_id
        return router_receipt_id


class ExecutionWorker:
    """Single-job SQLite worker using optimistic, expiring claims."""

    def __init__(
        self,
        *,
        worker_id: str | None = None,
        clock: Clock | None = None,
        router: DurableMockRouter | None = None,
        claim_ttl_ms: int = 30_000,
        retry_base_ms: int = 1_000,
        num_slices: int = 3,
        crash_after_router_receipt: bool = False,
    ) -> None:
        validate_execution_environment()
        self.worker_id = worker_id or str(uuid.uuid4())
        self.clock = clock or SystemClock()
        self.router = router or DurableMockRouter(clock=self.clock)
        self.claim_ttl_ms = claim_ttl_ms
        self.retry_base_ms = retry_base_ms
        self.num_slices = num_slices
        self.crash_after_router_receipt = crash_after_router_receipt

    async def run_once(self) -> WorkerResult:
        now = self.clock.now_ms()
        async with get_session() as session:
            candidate = (
                await session.execute(
                    select(ExecutionJobRow.execution_job_id)
                    .where(
                        ExecutionJobRow.next_attempt_at <= now,
                        or_(
                            ExecutionJobRow.status.in_(
                                [
                                    "PENDING",
                                    "RETRYABLE_FAILED",
                                    "PARTIALLY_COMPLETED",
                                ]
                            ),
                            and_(
                                ExecutionJobRow.status == "DISPATCHING",
                                ExecutionJobRow.claim_expires_at <= now,
                            ),
                        ),
                    )
                    .order_by(
                        ExecutionJobRow.next_attempt_at,
                        ExecutionJobRow.created_at,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
        if candidate is None:
            return WorkerResult(False, None, None)
        return await self.process_job(candidate)

    async def process_job(self, job_id: str) -> WorkerResult:
        now = self.clock.now_ms()
        async with get_session() as session:
            async with session.begin():
                claim = await session.execute(
                    update(ExecutionJobRow)
                    .where(
                        ExecutionJobRow.execution_job_id == job_id,
                        ExecutionJobRow.next_attempt_at <= now,
                        or_(
                            ExecutionJobRow.status.in_(
                                [
                                    "PENDING",
                                    "RETRYABLE_FAILED",
                                    "PARTIALLY_COMPLETED",
                                ]
                            ),
                            and_(
                                ExecutionJobRow.status == "DISPATCHING",
                                ExecutionJobRow.claim_expires_at <= now,
                            ),
                        ),
                    )
                    .values(
                        status="DISPATCHING",
                        claimed_by=self.worker_id,
                        claim_expires_at=now + self.claim_ttl_ms,
                        attempt_count=ExecutionJobRow.attempt_count + 1,
                        updated_at=now,
                        version=ExecutionJobRow.version + 1,
                    )
                )
                if claim.rowcount != 1:
                    return WorkerResult(False, job_id, None)

        await self._ensure_plan(job_id)
        async with get_session() as session:
            job = await session.get(ExecutionJobRow, job_id)
            slices = (
                await session.execute(
                    select(ExecutionSliceRow)
                    .where(
                        ExecutionSliceRow.execution_job_id == job_id,
                        ExecutionSliceRow.status != "COMPLETED",
                    )
                    .order_by(ExecutionSliceRow.sequence)
                )
            ).scalars().all()
        assert job is not None

        completed = 0
        failures: list[RouterError] = []
        for slice_row in slices:
            started = self.clock.now_ms()
            try:
                receipt_id = await self.router.execute(job, slice_row)
                if self.crash_after_router_receipt:
                    self.crash_after_router_receipt = False
                    raise SimulatedWorkerCrash()
                await self._record_slice_success(
                    job, slice_row, receipt_id, started, self.clock.now_ms()
                )
                completed += 1
            except RouterError as exc:
                await self._record_slice_failure(
                    job, slice_row, exc, started, self.clock.now_ms()
                )
                failures.append(exc)
                if not exc.retryable:
                    break

        return await self._finish_job(job_id, completed, failures)

    async def _ensure_plan(self, job_id: str) -> None:
        async with get_session() as session:
            existing = (
                await session.execute(
                    select(ExecutionSliceRow.slice_id)
                    .where(ExecutionSliceRow.execution_job_id == job_id)
                    .limit(1)
                )
            ).scalar_one_or_none()
            job = await session.get(ExecutionJobRow, job_id)
        if existing is not None:
            return
        assert job is not None
        seed = int(hashlib.sha256(job_id.encode()).hexdigest()[:8], 16)
        quantity = Decimal(job.net_quantity)
        min_lot = min(Decimal("0.001"), quantity)
        shredder = OrderShredder(
            min_lot_size=float(min_lot),
            num_fragments=self.num_slices,
            mean_interval_ms=1.0,
            seed=seed,
        )
        fragments = shredder.split_order(
            NetExposure(side=OrderSide(job.side), amount=float(quantity)),
            job.settlement_id,
            base_time_ms=self.clock.now_ms() - 10_000,
        )
        rows: list[ExecutionSliceRow] = []
        for sequence, fragment in enumerate(fragments):
            q = str(Decimal(str(fragment.amount)))
            content = {
                "execution_job_id": job_id,
                "sequence": sequence,
                "symbol": job.symbol,
                "side": job.side,
                "quantity": q,
                "plan_version": PLAN_VERSION,
            }
            key = _hash(content)
            rows.append(
                ExecutionSliceRow(
                    slice_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{job_id}:{sequence}")),
                    execution_job_id=job_id,
                    sequence=sequence,
                    symbol=job.symbol,
                    side=job.side,
                    quantity=q,
                    scheduled_at=fragment.execution_time,
                    address_ref=f"simulated-wallet:{sequence}",
                    route_config_json=_canonical({"router": "mock"}),
                    plan_version=PLAN_VERSION,
                    idempotency_key=key,
                    request_hash=_hash(content),
                    status="READY",
                    attempt_count=0,
                    is_synthetic=False,
                )
            )
        try:
            async with get_session() as session:
                async with session.begin():
                    session.add_all(rows)
        except IntegrityError:
            # Another worker planned the same deterministic sequence first.
            pass

    async def _record_slice_success(
        self,
        job: ExecutionJobRow,
        slice_row: ExecutionSliceRow,
        receipt_id: str,
        started: int,
        completed: int,
    ) -> None:
        async with get_session() as session:
            async with session.begin():
                current = await session.get(ExecutionSliceRow, slice_row.slice_id)
                assert current is not None
                if current.status != "COMPLETED":
                    current.status = "COMPLETED"
                    current.router_receipt_id = receipt_id
                    current.attempt_count += 1
                    current.error_code = None
                    current.error_message = None
                    session.add(
                        ExecutionAttemptRow(
                            attempt_id=str(uuid.uuid4()),
                            execution_job_id=job.execution_job_id,
                            slice_id=current.slice_id,
                            attempt_number=current.attempt_count,
                            started_at=started,
                            completed_at=completed,
                            outcome="COMPLETED",
                            retryable=False,
                        )
                    )

    async def _record_slice_failure(
        self,
        job: ExecutionJobRow,
        slice_row: ExecutionSliceRow,
        error: RouterError,
        started: int,
        completed: int,
    ) -> None:
        async with get_session() as session:
            async with session.begin():
                current = await session.get(ExecutionSliceRow, slice_row.slice_id)
                assert current is not None
                current.status = "RETRYABLE_FAILED" if error.retryable else "FAILED"
                current.attempt_count += 1
                current.error_code = error.code
                current.error_message = error.message
                session.add(
                    ExecutionAttemptRow(
                        attempt_id=str(uuid.uuid4()),
                        execution_job_id=job.execution_job_id,
                        slice_id=current.slice_id,
                        attempt_number=current.attempt_count,
                        started_at=started,
                        completed_at=completed,
                        outcome=current.status,
                        retryable=error.retryable,
                        error_code=error.code,
                        error_message=error.message,
                    )
                )

    async def _finish_job(
        self, job_id: str, completed_now: int, failures: list[RouterError]
    ) -> WorkerResult:
        now = self.clock.now_ms()
        async with get_session() as session:
            async with session.begin():
                job = await session.get(ExecutionJobRow, job_id)
                assert job is not None
                remaining = (
                    await session.execute(
                        select(ExecutionSliceRow).where(
                            ExecutionSliceRow.execution_job_id == job_id,
                            ExecutionSliceRow.status != "COMPLETED",
                        )
                    )
                ).scalars().all()
                if not remaining:
                    job.status = "COMPLETED"
                    job.completed_at = now
                    job.last_error_code = None
                    job.last_error_message = None
                else:
                    last = failures[-1] if failures else RouterError(
                        "INCOMPLETE", "execution remains incomplete", retryable=True
                    )
                    job.last_error_code = last.code
                    job.last_error_message = last.message
                    if not last.retryable or job.attempt_count >= job.max_attempts:
                        job.status = "DEAD_LETTER"
                    else:
                        already_done = (
                            await session.execute(
                                select(ExecutionSliceRow.slice_id).where(
                                    ExecutionSliceRow.execution_job_id == job_id,
                                    ExecutionSliceRow.status == "COMPLETED",
                                )
                            )
                        ).scalars().first()
                        job.status = (
                            "PARTIALLY_COMPLETED"
                            if already_done is not None
                            else "RETRYABLE_FAILED"
                        )
                        job.next_attempt_at = now + self.retry_base_ms * (
                            2 ** (job.attempt_count - 1)
                        )
                job.claimed_by = None
                job.claim_expires_at = None
                job.updated_at = now
                status = job.status
        return WorkerResult(
            True, job_id, status, completed_now, len(failures)
        )
