from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field, field_validator

from src.agent_protocol.common import require_aware, utc_now


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    SUPERSEDED = "SUPERSEDED"


class ApprovalRequest(BaseModel):
    approval_request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str
    trace_id: str
    thread_id: str
    proposed_intent_artifact_id: str
    signal_artifact_id: str
    risk_artifact_id: str
    constraint_capsule_id: str
    approval_digest: str
    requested_by: str
    originating_principal_id: str = Field(min_length=1)
    required_approver_id: str = Field(min_length=1)
    intent_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    side: str = Field(pattern="^(BUY|SELL)$")
    quantity: Decimal = Field(gt=0)
    limit_price: Decimal = Field(gt=0)
    binding_schema_version: str = "2.0"
    status: ApprovalStatus = ApprovalStatus.PENDING
    version: int = 1
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    resolution_reason_code: str | None = None

    @field_validator("created_at", "expires_at", "resolved_at")
    @classmethod
    def aware(cls, value, info):
        return None if value is None else require_aware(value, info.field_name)


class ApprovalDecision(BaseModel):
    approval_request_id: str
    expected_version: int = Field(ge=1)
    decision: ApprovalStatus
    operator_id: str = Field(min_length=1)
    reason_code: str = "OPERATOR_DECISION"


class RuntimeEvent(BaseModel):
    task_id: str
    trace_id: str
    sequence: int
    event_type: str
    reason_code: str | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    node_name: str | None = None
    created_at: datetime


class OperatorAuthorizer:
    """Small authorization boundary; production fails closed without config."""

    def authorize(self, operator_id: str) -> None:
        import os
        from src.agent_protocol.errors import ProtocolError

        if not operator_id:
            raise ProtocolError("OPERATOR_UNAUTHENTICATED", "anonymous approval")
        environment = os.getenv("APP_ENV", "development").casefold()
        if environment in {"test", "development"}:
            allowed = {
                item.strip() for item in
                os.getenv(
                    "APPROVAL_TEST_OPERATORS",
                    "test-operator,agent-a-approver,agent-b-approver",
                ).split(",")
                if item.strip()
            }
        else:
            configured = os.getenv("APPROVAL_OPERATOR_IDS", "")
            auth_mode = os.getenv("OPERATOR_AUTH_MODE", "").casefold()
            token_configured = bool(os.getenv("OPERATOR_TOKEN", ""))
            if not configured and auth_mode == "token" and token_configured:
                configured = "configured-operator"
            if not configured:
                raise ProtocolError(
                    "OPERATOR_AUTH_NOT_CONFIGURED",
                    "production operator authentication is not configured",
                )
            allowed = {item.strip() for item in configured.split(",") if item.strip()}
        if operator_id not in allowed:
            raise ProtocolError("OPERATOR_FORBIDDEN", operator_id)
