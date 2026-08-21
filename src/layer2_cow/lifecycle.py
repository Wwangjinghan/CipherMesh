"""Durable Layer-2 intent, settlement, and execution lifecycle services."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from ..privacy.proof_provider import ProofReceipt, VerificationResult
from .db import (
    BatchSettlementRow,
    ExecutionAttemptRow,
    ExecutionJobRow,
    ExecutionReceiptRow,
    ExecutionSliceRow,
    ProcessedIntentRow,
    get_session,
)
from .engine import BatchResult
from .models import Intent
from .netting import ExactNettingSummary, canonical_decimal

SCHEMA_VERSION = "1.0"
PLAN_VERSION = "1.0"
MIN_EXECUTION_QUANTITY = Decimal("0.00000001")


class IntentConflictError(RuntimeError):
    pass


class IntentApprovalError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class IntentRegistration:
    created: bool
    order_id: str
    status: str
    settlement_id: str | None


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def intent_payload_hash(intent: Intent) -> str:
    return _digest(intent.model_dump(mode="json", exclude_none=False))


async def inspect_intent_replay(
    intent: Intent, receipt: ProofReceipt
) -> IntentRegistration | None:
    """Return an idempotent prior result or raise for a conflicting replay."""
    payload_hash = intent_payload_hash(intent)
    async with get_session() as session:
        row = (
            await session.execute(
                select(ProcessedIntentRow).where(
                    or_(
                        ProcessedIntentRow.order_id == intent.order_id,
                        ProcessedIntentRow.proof_digest == receipt.proof_digest,
                        ProcessedIntentRow.nonce == intent.nonce,
                    )
                )
            )
        ).scalars().first()
    if row is None:
        return None
    if row.order_id == intent.order_id and row.payload_hash == payload_hash:
        return IntentRegistration(
            created=False,
            order_id=row.order_id,
            status=row.status,
            settlement_id=row.settlement_id,
        )
    raise IntentConflictError(
        "order ID, proof digest, or nonce is already bound to a different payload"
    )


async def register_verified_intent(
    intent: Intent,
    receipt: ProofReceipt,
    verification: VerificationResult,
    *,
    now_ms: int | None = None,
) -> IntentRegistration:
    """Insert a verified intent, relying on database uniqueness for races."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    payload_hash = intent_payload_hash(intent)
    row = ProcessedIntentRow(
        order_id=intent.order_id or "",
        task_id=intent.task_id or "",
        trace_id=intent.trace_id or intent.task_id or "",
        schema_version=intent.schema_version,
        payload_hash=payload_hash,
        proof_digest=receipt.proof_digest,
        provider=receipt.provider,
        nonce=intent.nonce or "",
        witness_commitment=intent.witness_hash,
        model_version=intent.model_version or "",
        circuit_version=intent.circuit_version or "",
        symbol=intent.symbol or intent.agent_id,
        side=intent.side.value,
        amount=str(Decimal(str(intent.amount))),
        limit_price=str(Decimal(str(intent.limit_price))),
        originating_principal_id=intent.originating_principal_id,
        approval_request_id=intent.approval_request_id,
        approval_digest=intent.approval_digest,
        coordination_batch_id=intent.coordination_batch_id,
        intent_json=_canonical_json(intent.model_dump(mode="json")),
        received_at=now,
        expires_at=intent.proof_expires_at or 0,
        verification_result="VALID" if verification.valid else "INVALID",
        settlement_id=None,
        status="VERIFIED",
    )
    try:
        async with get_session() as session:
            async with session.begin():
                session.add(row)
    except IntegrityError:
        prior = await inspect_intent_replay(intent, receipt)
        if prior is not None:
            return prior
        raise
    return IntentRegistration(True, row.order_id, row.status, None)


async def validate_coordinated_approval(intent: Intent, *, now_ms: int | None = None) -> None:
    """Fail closed when a coordinated intent is not bound to its approved resource."""
    if not intent.coordination_batch_id:
        return
    required = {
        "originating_principal_id": intent.originating_principal_id,
        "approval_request_id": intent.approval_request_id,
        "approval_digest": intent.approval_digest,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise IntentApprovalError(
            "INTENT_APPROVAL_BINDING_MISSING", ",".join(missing)
        )
    from src.agent_runtime.store import ApprovalRequestRow, AgentTaskRow
    from src.agent_runtime.state import CipherMeshState

    current_ms = int(time.time() * 1000) if now_ms is None else now_ms
    async with get_session() as session:
        approval = await session.get(ApprovalRequestRow, intent.approval_request_id)
        task_row = await session.get(AgentTaskRow, intent.task_id)
    if approval is None or task_row is None:
        raise IntentApprovalError("INTENT_APPROVAL_NOT_FOUND", intent.order_id or "")
    if approval.status != "APPROVED":
        raise IntentApprovalError("INTENT_APPROVAL_REQUIRED", approval.status)
    if approval.expires_at <= current_ms:
        raise IntentApprovalError("INTENT_APPROVAL_EXPIRED", approval.approval_request_id)
    state = CipherMeshState.model_validate_json(task_row.state_json)
    task = state.task_spec_snapshot
    expected = {
        "task_id": intent.task_id,
        "intent_id": intent.order_id,
        "originating_principal_id": intent.originating_principal_id,
        "approval_digest": intent.approval_digest,
        "symbol": intent.symbol,
        "side": intent.side.value,
        "quantity": str(Decimal(str(intent.amount))),
        "limit_price": str(Decimal(str(intent.limit_price))),
    }
    actual = {
        "task_id": approval.task_id,
        "intent_id": approval.intent_id,
        "originating_principal_id": approval.originating_principal_id,
        "approval_digest": approval.approval_digest,
        "symbol": approval.symbol,
        "side": approval.side,
        "quantity": str(Decimal(approval.quantity)),
        "limit_price": str(Decimal(approval.limit_price)),
    }
    if expected != actual or task.get("coordination_batch_id") != intent.coordination_batch_id:
        raise IntentApprovalError(
            "INTENT_APPROVAL_BINDING_MISMATCH",
            "intent no longer matches its approved resource",
        )
    if approval.signature_mode == "EIP712_V1":
        from src.agent_runtime.store import RuntimeStore
        try:
            await RuntimeStore().verify_signed_approval_evidence(
                approval.approval_request_id
            )
        except Exception as exc:
            code = getattr(exc, "code", "SIGNATURE_INVALID")
            raise IntentApprovalError(code, "signed approval evidence is invalid") from exc


async def load_unsettled_intents(*, include_coordinated: bool = True) -> list[Intent]:
    async with get_session() as session:
        query = select(ProcessedIntentRow).where(
            ProcessedIntentRow.status == "VERIFIED"
        )
        if not include_coordinated:
            query = query.where(ProcessedIntentRow.coordination_batch_id.is_(None))
        rows = (
            await session.execute(
                query.order_by(
                    ProcessedIntentRow.received_at, ProcessedIntentRow.order_id
                )
            )
        ).scalars().all()
    return [Intent.model_validate_json(row.intent_json) for row in rows]


def _batch_result_json(
    result: BatchResult, exact_summary: ExactNettingSummary | None = None,
) -> str:
    value = {
            "batch_id": result.batch_id,
            "clearing_price": result.clearing_price,
            "matched_volume": result.matched_volume,
            "fills": [
                {
                    "agent_id": fill.agent_id,
                    "side": fill.side.value,
                    "original_amount": fill.original_amount,
                    "filled_amount": fill.filled_amount,
                    "remaining_amount": fill.remaining_amount,
                    "fill_price": fill.fill_price,
                    "is_fully_filled": fill.is_fully_filled,
                }
                for fill in result.fills
            ],
            "net_exposure": result.match_result.net_exposure.model_dump(mode="json"),
        }
    if exact_summary is not None:
        value["exact_netting"] = exact_summary.api_dict()
    return _canonical_json(value)


async def persist_batch_and_execution_jobs(
    result: BatchResult,
    intents: Iterable[Intent],
    *,
    now_ms: int | None = None,
    fail_after_settlement: bool = False,
    exact_summary: ExactNettingSummary | None = None,
    correlation_id: str | None = None,
) -> list[str]:
    """Commit settlement and non-zero execution outbox job atomically."""
    intents = list(intents)
    now = int(time.time() * 1000) if now_ms is None else now_ms
    symbol = next((i.symbol or i.agent_id for i in intents), "UNKNOWN")
    trace_id = correlation_id or next(
        (i.trace_id for i in intents if i.trace_id), result.batch_id
    )
    exposure = result.match_result.net_exposure
    quantity = (
        exact_summary.external_execution_quantity
        if exact_summary is not None else Decimal(str(exposure.amount))
    )
    net_side = exact_summary.net_side if exact_summary is not None else (
        exposure.side.value if exposure.side else None
    )
    job_ids: list[str] = []

    async with get_session() as session:
        async with session.begin():
            existing = await session.get(BatchSettlementRow, result.batch_id)
            if existing is not None:
                jobs = (
                    await session.execute(
                        select(ExecutionJobRow.execution_job_id).where(
                            ExecutionJobRow.settlement_id == result.batch_id
                        )
                    )
                ).scalars().all()
                return list(jobs)

            session.add(
                BatchSettlementRow(
                    settlement_id=result.batch_id,
                    trace_id=trace_id,
                    symbol=symbol,
                    clearing_price=canonical_decimal(
                        Decimal(str(result.clearing_price))
                    ),
                    matched_volume=canonical_decimal(
                        Decimal(str(result.matched_volume))
                    ),
                    net_side=net_side,
                    net_quantity=canonical_decimal(quantity),
                    result_json=_batch_result_json(result, exact_summary),
                    settled_at=now,
                )
            )
            if fail_after_settlement:
                raise RuntimeError("injected settlement transaction failure")

            order_ids = [i.order_id for i in intents if i.order_id]
            if order_ids:
                rows = (
                    await session.execute(
                        select(ProcessedIntentRow).where(
                            ProcessedIntentRow.order_id.in_(order_ids)
                        )
                    )
                ).scalars().all()
                for row in rows:
                    row.settlement_id = result.batch_id
                    row.status = "SETTLED"

            if net_side is not None and quantity >= MIN_EXECUTION_QUANTITY:
                job_id = str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"ciphermesh:{result.batch_id}:{symbol}:{net_side}",
                    )
                )
                session.add(
                    ExecutionJobRow(
                        execution_job_id=job_id,
                        settlement_id=result.batch_id,
                        trace_id=trace_id,
                        symbol=symbol,
                        side=net_side,
                        net_quantity=canonical_decimal(quantity),
                        constraints_json=_canonical_json(
                            {"limit_prices": [str(i.limit_price) for i in intents]}
                        ),
                        router_mode="mock",
                        status="PENDING",
                        attempt_count=0,
                        max_attempts=3,
                        next_attempt_at=now,
                        created_at=now,
                        updated_at=now,
                        version=0,
                    )
                )
                job_ids.append(job_id)
            # The opt-in Sepolia internal DvP outbox is committed with the
            # authoritative settlement. It remains separate from the existing
            # residual ExecutionJob and is inert in every non-testnet profile.
            from ..testnet.service import add_onchain_job_to_session

            add_onchain_job_to_session(
                session,
                result,
                intents,
                exact_summary,
                trace_id=trace_id,
                now_ms=now,
            )
    return job_ids


async def lifecycle_by_trace(trace_id: str) -> dict[str, Any]:
    async with get_session() as session:
        intents = (
            await session.execute(
                select(ProcessedIntentRow).where(
                    or_(
                        ProcessedIntentRow.trace_id == trace_id,
                        ProcessedIntentRow.task_id == trace_id,
                    )
                )
            )
        ).scalars().all()
        settlement_ids = [row.settlement_id for row in intents if row.settlement_id]
        jobs = (
            await session.execute(
                select(ExecutionJobRow).where(
                    or_(
                        ExecutionJobRow.trace_id == trace_id,
                        ExecutionJobRow.settlement_id.in_(settlement_ids or [""]),
                    )
                )
            )
        ).scalars().all()
    return {
        "trace_id": trace_id,
        "intents": [
            {
                "order_id": row.order_id,
                "task_id": row.task_id,
                "status": row.status,
                "proof_digest": row.proof_digest,
                "provider": row.provider,
                "witness_commitment": row.witness_commitment,
                "model_version": row.model_version,
                "circuit_version": row.circuit_version,
                "verification_result": row.verification_result,
                "settlement_id": row.settlement_id,
            }
            for row in intents
        ],
        "execution_jobs": [_job_dict(row) for row in jobs],
    }


def _job_dict(row: ExecutionJobRow) -> dict[str, Any]:
    return {
        "execution_job_id": row.execution_job_id,
        "settlement_id": row.settlement_id,
        "trace_id": row.trace_id,
        "symbol": row.symbol,
        "side": row.side,
        "net_quantity": row.net_quantity,
        "router_mode": row.router_mode,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "max_attempts": row.max_attempts,
        "next_attempt_at": row.next_attempt_at,
        "last_error_code": row.last_error_code,
        "last_error_message": row.last_error_message,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "completed_at": row.completed_at,
        "version": row.version,
    }


async def execution_job_detail(job_id: str) -> dict[str, Any] | None:
    async with get_session() as session:
        job = await session.get(ExecutionJobRow, job_id)
        if job is None:
            return None
        slices = (
            await session.execute(
                select(ExecutionSliceRow)
                .where(ExecutionSliceRow.execution_job_id == job_id)
                .order_by(ExecutionSliceRow.sequence)
            )
        ).scalars().all()
        attempts = (
            await session.execute(
                select(ExecutionAttemptRow)
                .where(ExecutionAttemptRow.execution_job_id == job_id)
                .order_by(ExecutionAttemptRow.started_at)
            )
        ).scalars().all()
        receipts = (
            await session.execute(
                select(ExecutionReceiptRow).where(
                    ExecutionReceiptRow.execution_job_id == job_id
                )
            )
        ).scalars().all()
    return {
        **_job_dict(job),
        "slices": [
            {
                "slice_id": row.slice_id,
                "sequence": row.sequence,
                "side": row.side,
                "quantity": row.quantity,
                "scheduled_at": row.scheduled_at,
                "address_ref": row.address_ref,
                "idempotency_key": row.idempotency_key,
                "status": row.status,
                "router_receipt_id": row.router_receipt_id,
                "attempt_count": row.attempt_count,
                "error_code": row.error_code,
                "error_message": row.error_message,
                "synthetic": row.is_synthetic,
            }
            for row in slices
        ],
        "attempts": [
            {
                "attempt_id": row.attempt_id,
                "slice_id": row.slice_id,
                "attempt_number": row.attempt_number,
                "started_at": row.started_at,
                "completed_at": row.completed_at,
                "outcome": row.outcome,
                "retryable": row.retryable,
                "error_code": row.error_code,
                "error_message": row.error_message,
            }
            for row in attempts
        ],
        "receipts": [
            {
                "receipt_id": row.receipt_id,
                "slice_id": row.slice_id,
                "router": row.router,
                "router_receipt_id": row.router_receipt_id,
                "status": row.status,
                "executed_quantity": row.executed_quantity,
                "created_at": row.created_at,
            }
            for row in receipts
        ],
    }
