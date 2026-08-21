"""InnovateX P0 coordinated dual-principal demo and read model.

This module composes the existing Agent Runtime, approval store, Layer-2
settlement, and Layer-3 mock worker. Production modules do not depend on it.
"""

from __future__ import annotations

import asyncio
import json
import uuid
import time
from datetime import timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from src.agent_protocol.common import utc_now
from src.agent_protocol.errors import ProtocolError
from src.agent_protocol.tasks import MAX_DETERMINISTIC_SEED
from src.agent_runtime.api import runtime
from src.agent_runtime.models import ApprovalDecision, ApprovalStatus
from src.agent_runtime.models import SignatureMode
from src.agent_runtime.state import CipherMeshState, TaskStatus
from src.agent_runtime.store import AgentTaskRow
from src.auth import require_operator
from src.config import load_settings
from src.layer2_cow.db import (
    BatchSettlementRow, ExecutionJobRow, ProcessedIntentRow, get_session, init_db,
)
from src.layer2_cow.engine import BatchAuctionEngine
from src.layer2_cow.lifecycle import (
    execution_job_detail, load_unsettled_intents,
    persist_batch_and_execution_jobs,
)
from src.layer2_cow.models import Batch
from src.layer2_cow.netting import calculate_exact_netting, canonical_decimal
from src.layer3_stealth.worker import ExecutionWorker


router = APIRouter(prefix="/api/coordination", tags=["innovatex-p0"])
_settlement_lock = asyncio.Lock()


class CreateNettingDemoRequest(BaseModel):
    deterministic_seed: int = Field(
        default=17, ge=0, le=MAX_DETERMINISTIC_SEED
    )


class CoordinationError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _http_error(exc: CoordinationError | ProtocolError) -> HTTPException:
    if isinstance(exc, CoordinationError):
        status = exc.status_code
    elif exc.code in {"TASK_NOT_FOUND", "APPROVAL_NOT_FOUND"}:
        status = 404
    elif exc.code in {
        "APPROVAL_PRINCIPAL_MISMATCH", "OPERATOR_FORBIDDEN",
    }:
        status = 403
    else:
        status = 409
    return HTTPException(
        status_code=status,
        detail={"error_code": exc.code, "message": exc.message},
    )


async def _member_states(batch_id: str):
    async with get_session() as session:
        rows = (await session.execute(select(AgentTaskRow))).scalars().all()
    states = []
    for row in rows:
        parsed = CipherMeshState.model_validate_json(row.state_json)
        if parsed.task_spec_snapshot.get("coordination_batch_id") == batch_id:
            states.append(parsed)
    return sorted(states, key=lambda item: item.task_id)


async def create_netting_demo(seed: int = 17) -> dict[str, Any]:
    """Create two independent approval requests; no matching occurs yet."""
    await init_db()
    batch_id = str(uuid.uuid4())
    common = {
        "symbol": "BTC/USDT",
        "equity": 10_000_000,
        "risk_cap": 1.0,
        "max_steps": 32,
        "tool_budget": 20,
        "token_budget": 0,
        "max_replans": 3,
        "execute": False,
        "deterministic_seed": seed,
        "coordination_batch_id": batch_id,
        "order_limit_price": 65_000,
    }
    await runtime.create_task(
        **common,
        scenario="BUY",
        requested_quantity=100,
        originating_principal_id="agent-a-principal",
        required_approver_id="agent-a-approver",
    )
    await runtime.create_task(
        **common,
        scenario="SELL",
        requested_quantity=80,
        originating_principal_id="agent-b-principal",
        required_approver_id="agent-b-approver",
    )
    return await coordination_view(batch_id)


async def settle_coordination_batch(batch_id: str) -> dict[str, Any]:
    """Consume both approved intents once and execute only exact residual net."""
    await init_db()
    async with _settlement_lock:
        async with get_session() as session:
            existing = await session.get(BatchSettlementRow, batch_id)
        if existing is not None:
            return await coordination_view(batch_id)

        states = await _member_states(batch_id)
        if len(states) != 2:
            raise CoordinationError(
                "BATCH_MEMBERSHIP_INVALID", "shared batch requires exactly two members"
            )
        specs = [runtime._task(state) for state in states]
        if len({spec.originating_principal_id for spec in specs}) != 2:
            raise CoordinationError(
                "BATCH_PRINCIPALS_NOT_INDEPENDENT", "principals must be distinct"
            )
        if len({spec.required_approver_id for spec in specs}) != 2:
            raise CoordinationError(
                "BATCH_APPROVERS_NOT_INDEPENDENT", "approvers must be distinct"
            )

        approval_modes: set[SignatureMode] = set()
        for state, spec in zip(states, specs, strict=True):
            approval = await runtime.store.get_approval(state.task_id)
            approval_modes.add(approval.signature_mode)
            if approval.status != ApprovalStatus.APPROVED:
                raise CoordinationError(
                    "BATCH_APPROVAL_REQUIRED",
                    f"task {state.task_id} approval is {approval.status.value}",
                )
            state.assert_resumable()
            if approval.resolved_by != spec.required_approver_id:
                raise CoordinationError(
                    "BATCH_APPROVER_MISMATCH", "approval actor is not resource owner"
                )
            if approval.expires_at <= utc_now():
                raise CoordinationError(
                    "BATCH_APPROVAL_EXPIRED", approval.approval_request_id
                )
            await runtime._verify_approval_digest(state, approval)
            if approval.signature_mode == SignatureMode.EIP712_V1:
                await runtime.store.verify_signed_approval_evidence(
                    approval.approval_request_id
                )
            await runtime._validate_resume_inputs(state)
            if state.current_status != TaskStatus.WAITING_BATCH:
                raise CoordinationError(
                    "BATCH_INTENT_NOT_READY", state.current_status.value
                )

        if len(approval_modes) != 1:
            raise CoordinationError(
                "BATCH_SIGNATURE_MODE_MISMATCH",
                "signed and unsigned approvals cannot share a batch",
            )
        settings = load_settings()
        if (
            settings.approval_signature_mode == SignatureMode.EIP712_V1.value
            and approval_modes != {SignatureMode.EIP712_V1}
        ):
            raise CoordinationError(
                "BATCH_SIGNATURE_REQUIRED", "demo-signed requires two signed approvals"
            )

        unsettled = await load_unsettled_intents()
        intents = [
            item for item in unsettled if item.coordination_batch_id == batch_id
        ]
        if len(intents) != 2 or len({item.order_id for item in intents}) != 2:
            raise CoordinationError(
                "BATCH_INTENT_COUNT_INVALID", "two unique verified intents are required"
            )
        async with get_session() as session:
            verified_rows = (
                await session.execute(
                    select(ProcessedIntentRow).where(
                        ProcessedIntentRow.coordination_batch_id == batch_id
                    )
                )
            ).scalars().all()
        now_ms = int(time.time() * 1000)
        if any(row.verification_result != "VALID" for row in verified_rows):
            raise CoordinationError(
                "BATCH_PROOF_INVALID", "every coordinated intent needs a valid proof"
            )
        if any(row.expires_at <= now_ms for row in verified_rows):
            raise CoordinationError(
                "BATCH_PROOF_EXPIRED", "a coordinated proof receipt has expired"
            )
        if {item.side.value for item in intents} != {"BUY", "SELL"}:
            raise CoordinationError(
                "BATCH_SIDES_INCOMPATIBLE", "one BUY and one SELL are required"
            )
        if len({item.symbol for item in intents}) != 1:
            raise CoordinationError(
                "BATCH_ASSET_MISMATCH", "intents must use the same asset"
            )

        exact = calculate_exact_netting(intents)
        result = BatchAuctionEngine().run_batch(
            Batch(batch_id=batch_id, intents=intents)
        )
        if (
            Decimal(str(result.matched_volume))
            != exact.internal_matched_quantity
            or Decimal(str(result.clearing_price)) != exact.clearing_price
        ):
            raise CoordinationError(
                "BATCH_ENGINE_ACCOUNTING_MISMATCH",
                "matching engine and exact accounting disagree",
                status_code=500,
            )
        job_ids = await persist_batch_and_execution_jobs(
            result,
            intents,
            exact_summary=exact,
            correlation_id=batch_id,
        )
        worker = ExecutionWorker()
        for _ in job_ids:
            await worker.run_once()

        for state in states:
            state.settlement_id = batch_id
            state.execution_job_ids = list(job_ids)
            for job_id in job_ids:
                detail = await execution_job_detail(job_id)
                if detail:
                    state.final_receipt_ids.extend(
                        receipt["receipt_id"] for receipt in detail["receipts"]
                        if receipt["receipt_id"] not in state.final_receipt_ids
                    )
            await runtime.store.append_event(
                state, "BATCH_MATCHED", reason_code=batch_id,
                dedupe_key=f"BATCH_MATCHED:{batch_id}",
            )
            await runtime.store.append_event(
                state, "NET_EXPOSURE_CREATED", reason_code=batch_id,
                dedupe_key=f"NET_EXPOSURE_CREATED:{batch_id}",
            )
            for job_id in job_ids:
                await runtime.store.append_event(
                    state, "EXECUTION_JOB_CREATED", reason_code=batch_id,
                    dedupe_key=f"EXECUTION_JOB_CREATED:{job_id}",
                )
            if state.current_status == TaskStatus.WAITING_BATCH:
                state.transition(TaskStatus.SUCCEEDED)
            await runtime.store.append_event(
                state, "TASK_COMPLETED", reason_code=batch_id,
                dedupe_key=f"TASK_COMPLETED:{batch_id}",
            )
            await runtime.store.save_state(state)
            await runtime.store.checkpoint(state, "COORDINATED_SETTLEMENT")
    return await coordination_view(batch_id)


async def coordination_view(batch_id: str) -> dict[str, Any]:
    await init_db()
    states = await _member_states(batch_id)
    if not states:
        raise CoordinationError("BATCH_NOT_FOUND", batch_id, status_code=404)

    approvals = []
    for state in states:
        try:
            approvals.append(await runtime.store.get_approval(state.task_id))
        except ProtocolError:
            pass
    by_task = {item.task_id: item for item in approvals}
    async with get_session() as session:
        intent_rows = (
            await session.execute(
                select(ProcessedIntentRow).where(
                    ProcessedIntentRow.coordination_batch_id == batch_id
                )
            )
        ).scalars().all()
        settlement = await session.get(BatchSettlementRow, batch_id)
        jobs = (
            await session.execute(
                select(ExecutionJobRow).where(
                    ExecutionJobRow.settlement_id == batch_id
                )
            )
        ).scalars().all()

    gross_intents = []
    row_by_task = {row.task_id: row for row in intent_rows}
    for state in sorted(states, key=lambda item: item.signal_decision or ""):
        spec = runtime._task(state)
        approval = by_task.get(state.task_id)
        row = row_by_task.get(state.task_id)
        gross_intents.append({
            "agent": spec.originating_principal_id,
            "required_approver": spec.required_approver_id,
            "task_id": state.task_id,
            "trace_id": state.trace_id,
            "asset": spec.symbol,
            "side": approval.side if approval else state.signal_decision,
            "quantity": (
                canonical_decimal(approval.quantity) if approval else None
            ),
            "limit_price": (
                canonical_decimal(approval.limit_price) if approval else None
            ),
            "approval_status": approval.status.value if approval else "NOT_CREATED",
            "approval_version": approval.version if approval else None,
            "approval_request_id": (
                approval.approval_request_id if approval else None
            ),
            "approval_expiry": (
                approval.expires_at.astimezone(timezone.utc).isoformat()
                if approval else None
            ),
            "approval_digest": approval.approval_digest if approval else None,
            "signature_mode": (
                approval.signature_mode.value if approval else "DISABLED"
            ),
            "intent_commitment": (
                approval.intent_commitment if approval else None
            ),
            "expected_signer_address": (
                approval.expected_signer_address if approval else None
            ),
            "expected_key_version": (
                approval.expected_key_version if approval else None
            ),
            "verified_signer_address": (
                approval.verified_signer_address if approval else None
            ),
            "signature_status": (
                "VERIFIED" if approval and approval.signature_verified_at else
                "REQUIRED" if approval and approval.signature_mode == SignatureMode.EIP712_V1 else
                "DISABLED"
            ),
            "nonce_status": (
                "CONSUMED" if approval and approval.nonce_consumed_at else
                "AVAILABLE" if approval and approval.authorization_nonce else
                "DISABLED"
            ),
            "authorization_nonce_short": (
                approval.authorization_nonce[:14] if approval and approval.authorization_nonce else None
            ),
            "proof_status": row.verification_result if row else "NOT_SUBMITTED",
            "proof_provider": row.provider if row else None,
            "intent_id": row.order_id if row else (
                approval.intent_id if approval else None
            ),
            "intent_status": row.status if row else "NOT_SUBMITTED",
        })

    exact_data = None
    match = None
    if settlement is not None:
        persisted = json.loads(settlement.result_json)
        exact_data = persisted.get("exact_netting")
        buyer = next(item for item in gross_intents if item["side"] == "BUY")
        seller = next(item for item in gross_intents if item["side"] == "SELL")
        match = {
            "batch_id": batch_id,
            "buyer": buyer["agent"],
            "seller": seller["agent"],
            "matched_quantity": exact_data["internal_matched_quantity"],
            "match_price": canonical_decimal(Decimal(settlement.clearing_price)),
            "pricing_source": "single-price maximum-volume call auction",
            "matching_timestamp": settlement.settled_at,
            "settlement_status": "SETTLED",
        }

    event_rows = []
    for state in states:
        for event in await runtime.store.events(state.task_id):
            event_rows.append({
                **event.model_dump(mode="json"),
                "correlation_id": batch_id,
            })
    event_rows.sort(key=lambda item: (item["created_at"], item["task_id"], item["sequence"]))

    if settlement is not None:
        status = "EXECUTED" if jobs and all(job.status == "COMPLETED" for job in jobs) else "SETTLED"
    elif any(item.status == ApprovalStatus.REJECTED for item in approvals):
        status = "REJECTED"
    elif any(item.status == ApprovalStatus.EXPIRED for item in approvals):
        status = "EXPIRED"
    elif len(approvals) == 2 and all(
        item.status == ApprovalStatus.APPROVED for item in approvals
    ):
        status = "READY_TO_SETTLE"
    else:
        status = "WAITING_APPROVAL"

    from .testnet.service import get_job_for_settlement

    testnet_settlement = await get_job_for_settlement(batch_id)
    return {
        "batch_id": batch_id,
        "correlation_id": batch_id,
        "status": status,
        "simulation_only": True,
        "router_mode": "mock",
        "gross_intents": gross_intents,
        "internal_match": match,
        "net_exposure": exact_data,
        "execution_jobs": [
            {
                "execution_job_id": job.execution_job_id,
                "side": job.side,
                "quantity": job.net_quantity,
                "status": job.status,
                "router_mode": job.router_mode,
                "attempt_count": job.attempt_count,
            }
            for job in jobs
        ],
        "audit_events": event_rows,
        "testnet_settlement": testnet_settlement,
    }


@router.post("/demo")
async def create_demo(
    request: CreateNettingDemoRequest,
    _operator: str = Depends(require_operator),
):
    try:
        return await create_netting_demo(request.deterministic_seed)
    except (CoordinationError, ProtocolError) as exc:
        raise _http_error(exc) from exc


@router.get("/{batch_id}")
async def get_batch(batch_id: str, _operator: str = Depends(require_operator)):
    try:
        return await coordination_view(batch_id)
    except (CoordinationError, ProtocolError) as exc:
        raise _http_error(exc) from exc


@router.post("/{batch_id}/settle")
async def settle_batch(batch_id: str, _operator: str = Depends(require_operator)):
    try:
        return await settle_coordination_batch(batch_id)
    except (CoordinationError, ProtocolError) as exc:
        raise _http_error(exc) from exc
