from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

from src.agent_protocol.common import require_aware, utc_now
from src.crypto_governance.signatures import ApprovalSignatureEnvelope


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    SUPERSEDED = "SUPERSEDED"


class SignatureMode(str, Enum):
    DISABLED = "DISABLED"
    EIP712_V1 = "EIP712_V1"


class KeyBindingStatus(str, Enum):
    ACTIVE = "ACTIVE"
    REVOKED = "REVOKED"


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
    agent_id: str = "supervisor-agent"
    intent_version: str = "1.0"
    policy_version: str = "risk-v1"
    constraint_digest: str = ""
    signature_mode: SignatureMode = SignatureMode.DISABLED
    canonical_intent_version: str | None = None
    intent_commitment_scheme: str | None = None
    intent_commitment: str | None = None
    commitment_salt: str | None = None
    signature_domain: str | None = None
    authorization_nonce: str | None = None
    signature_deadline: datetime | None = None
    signature_scheme: str | None = None
    expected_signer_address: str | None = None
    expected_key_version: int | None = None
    verified_signer_address: str | None = None
    signature_digest: str | None = None
    signature_verified_at: datetime | None = None
    nonce_consumed_at: datetime | None = None
    status: ApprovalStatus = ApprovalStatus.PENDING
    version: int = 1
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    resolution_reason_code: str | None = None

    @field_validator(
        "created_at", "expires_at", "resolved_at", "signature_deadline",
        "signature_verified_at", "nonce_consumed_at",
    )
    @classmethod
    def aware(cls, value, info):
        return None if value is None else require_aware(value, info.field_name)

    @model_validator(mode="after")
    def signed_fields_are_complete(self):
        if self.signature_mode == SignatureMode.EIP712_V1:
            required = {
                "canonical_intent_version": self.canonical_intent_version,
                "intent_commitment_scheme": self.intent_commitment_scheme,
                "intent_commitment": self.intent_commitment,
                "commitment_salt": self.commitment_salt,
                "signature_domain": self.signature_domain,
                "authorization_nonce": self.authorization_nonce,
                "signature_deadline": self.signature_deadline,
                "signature_scheme": self.signature_scheme,
                "expected_signer_address": self.expected_signer_address,
                "expected_key_version": self.expected_key_version,
                "constraint_digest": self.constraint_digest,
            }
            missing = [name for name, value in required.items() if value is None or value == ""]
            if missing:
                raise ValueError("signed approval fields missing: " + ", ".join(missing))
            if self.signature_deadline and self.signature_deadline > self.expires_at:
                raise ValueError("signature deadline cannot exceed approval expiry")
        return self


class ApprovalDecision(BaseModel):
    approval_request_id: str
    expected_version: int = Field(ge=1)
    decision: ApprovalStatus
    operator_id: str = Field(min_length=1)
    reason_code: str = "OPERATOR_DECISION"
    signature_envelope: ApprovalSignatureEnvelope | None = None


class ApproverKeyBinding(BaseModel):
    binding_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    approver_id: str = Field(min_length=1)
    signature_scheme: str = "EIP712_V1"
    signer_address: str
    key_version: int = Field(ge=1)
    deployment_domain: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    status: KeyBindingStatus = KeyBindingStatus.ACTIVE
    valid_from: datetime = Field(default_factory=utc_now)
    valid_until: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    revoked_at: datetime | None = None

    @field_validator("valid_from", "valid_until", "created_at", "revoked_at")
    @classmethod
    def binding_times_aware(cls, value, info):
        return None if value is None else require_aware(value, info.field_name)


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
