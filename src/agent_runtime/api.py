from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AliasChoices, BaseModel, Field, model_validator

from src.agent_protocol.errors import ProtocolError
from src.agent_protocol.tasks import MAX_DETERMINISTIC_SEED
from src.auth import require_operator
from src.layer2_cow.db import init_db
from src.crypto_governance.signatures import ApprovalSignatureEnvelope

from .models import ApprovalDecision, ApprovalStatus
from .runtime import DynamicAgentRuntime


router = APIRouter(prefix="/agent/tasks", tags=["agent-runtime"])
runtime = DynamicAgentRuntime()


class CreateAgentTaskRequest(BaseModel):
    symbol: str = "BTC/USDT"
    scenario: str = "NATURAL"
    equity: float = Field(default=10_000, ge=0)
    risk_cap: float = Field(default=.1, ge=0, le=1)
    requested_quantity: float | None = Field(default=None, gt=0)
    max_steps: int = Field(default=32, ge=1)
    tool_budget: int = Field(default=20, ge=0)
    token_budget: int = Field(default=0, ge=0)
    max_replans: int = Field(default=3, ge=0)
    max_research_retries: int = Field(default=2, ge=0, le=10)
    max_quant_rechecks: int = Field(default=2, ge=0, le=10)
    force_low_research: bool = False
    force_conflict: bool = False
    persistent_conflict: bool = False
    conflict_resolution: str = "QUANT"
    deterministic_seed: int = Field(
        default=17,
        ge=0,
        le=MAX_DETERMINISTIC_SEED,
        validation_alias=AliasChoices("deterministic_seed", "random_seed"),
    )
    execute: bool = True
    originating_principal_id: str = Field(default="demo-principal", min_length=1)
    required_approver_id: str = Field(default="test-operator", min_length=1)
    coordination_batch_id: str | None = None
    order_limit_price: float | None = Field(default=None, gt=0)

    @model_validator(mode="before")
    @classmethod
    def consistent_seed_aliases(cls, value):
        if isinstance(value, dict):
            current = value.get("deterministic_seed")
            legacy = value.get("random_seed")
            if current is not None and legacy is not None and current != legacy:
                raise ValueError(
                    "deterministic_seed and random_seed must match when both are provided"
                )
        return value


class ResolveApprovalRequest(BaseModel):
    approval_request_id: str
    expected_version: int = Field(ge=1)
    decision: ApprovalStatus
    reason_code: str = "OPERATOR_DECISION"
    signature_envelope: ApprovalSignatureEnvelope | None = None


def _http_error(exc: ProtocolError) -> HTTPException:
    if exc.code in {
        "APPROVAL_CONFLICT", "APPROVAL_VERSION_CONFLICT",
        "APPROVAL_EXPIRED", "TASK_ALREADY_TERMINAL", "NONCE_ALREADY_USED",
    }:
        status = 409
    elif exc.code in {
        "OPERATOR_FORBIDDEN", "OPERATOR_UNAUTHENTICATED",
        "APPROVAL_PRINCIPAL_MISMATCH",
        "SIGNER_MISMATCH", "KEY_REVOKED",
    }:
        status = 403
    elif exc.code in {"TASK_NOT_FOUND", "APPROVAL_NOT_FOUND"}:
        status = 404
    else:
        status = 400
    return HTTPException(
        status_code=status, detail={"error_code": exc.code, "message": exc.message}
    )


@router.get("")
async def list_agent_tasks(
    limit: int = 50,
    _operator: str = Depends(require_operator),
):
    await init_db()
    return await runtime.store.list_tasks(limit)


@router.post("")
async def create_agent_task(
    request: CreateAgentTaskRequest,
    _operator: str = Depends(require_operator),
):
    try:
        return await runtime.create_task(**request.model_dump())
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/{task_id}")
async def get_agent_task(
    task_id: str,
    _operator: str = Depends(require_operator),
):
    try:
        return await runtime.store.load_state(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/{task_id}/events")
async def get_agent_events(
    task_id: str,
    _operator: str = Depends(require_operator),
):
    try:
        await runtime.store.load_state(task_id)
        return await runtime.store.events(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/{task_id}/approval")
async def get_agent_approval(
    task_id: str,
    _operator: str = Depends(require_operator),
):
    try:
        return await runtime.store.get_approval(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/approvals/{approval_request_id}/signing-package")
async def get_approval_signing_package(
    approval_request_id: str,
    operator: str = Depends(require_operator),
):
    try:
        return await runtime.store.approval_signing_package(
            approval_request_id, operator, runtime.operator_authorizer
        )
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.post("/{task_id}/approval")
async def resolve_agent_approval(
    task_id: str,
    decision: ResolveApprovalRequest,
    operator: str = Depends(require_operator),
):
    try:
        before = await runtime.store.get_approval(task_id)
        was_resolved = (
            before.status == decision.decision
            and before.resolved_by == operator
        )
        state = await runtime.approve(
            task_id,
            ApprovalDecision(
                **decision.model_dump(),
                operator_id=operator,
            ),
        )
        return {
            **state.model_dump(mode="json"),
            "idempotent_replay": was_resolved,
        }
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.post("/{task_id}/cancel")
async def cancel_agent_task(
    task_id: str,
    _operator: str = Depends(require_operator),
):
    try:
        return await runtime.cancel(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.post("/{task_id}/resume")
async def resume_agent_task(
    task_id: str,
    _operator: str = Depends(require_operator),
):
    try:
        return await runtime.resume(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc
