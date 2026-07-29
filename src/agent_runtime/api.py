from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.agent_protocol.errors import ProtocolError

from .models import ApprovalDecision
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
    execute: bool = True


def _http_error(exc: ProtocolError) -> HTTPException:
    if exc.code in {
        "APPROVAL_CONFLICT", "APPROVAL_VERSION_CONFLICT",
        "TASK_ALREADY_TERMINAL",
    }:
        status = 409
    elif exc.code in {"OPERATOR_FORBIDDEN", "OPERATOR_UNAUTHENTICATED"}:
        status = 403
    elif exc.code in {"TASK_NOT_FOUND", "APPROVAL_NOT_FOUND"}:
        status = 404
    else:
        status = 400
    return HTTPException(
        status_code=status, detail={"error_code": exc.code, "message": exc.message}
    )


@router.post("")
async def create_agent_task(request: CreateAgentTaskRequest):
    try:
        return await runtime.create_task(**request.model_dump())
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/{task_id}")
async def get_agent_task(task_id: str):
    try:
        return await runtime.store.load_state(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/{task_id}/events")
async def get_agent_events(task_id: str):
    try:
        await runtime.store.load_state(task_id)
        return await runtime.store.events(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.get("/{task_id}/approval")
async def get_agent_approval(task_id: str):
    try:
        return await runtime.store.get_approval(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.post("/{task_id}/approval")
async def resolve_agent_approval(task_id: str, decision: ApprovalDecision):
    try:
        return await runtime.approve(task_id, decision)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.post("/{task_id}/cancel")
async def cancel_agent_task(task_id: str):
    try:
        return await runtime.cancel(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc


@router.post("/{task_id}/resume")
async def resume_agent_task(task_id: str):
    try:
        return await runtime.resume(task_id)
    except ProtocolError as exc:
        raise _http_error(exc) from exc
