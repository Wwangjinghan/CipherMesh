from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .common import (
    contains_forbidden_reasoning,
    content_digest,
    require_aware,
    utc_now,
)


class _Payload(BaseModel):
    model_config = {"extra": "forbid"}


class MarketSnapshotPayload(_Payload):
    symbol: str
    timestamp: int
    price: float = Field(gt=0)
    prices: list[float]
    data_source: str
    freshness_ms: int = Field(ge=0)
    simulated: bool


class ResearchArtifactPayload(_Payload):
    hypothesis: str
    market_regime: str
    sentiment: str
    confidence: float = Field(ge=0, le=1)
    citation_refs: list[str]
    evidence_summary: list[str]
    risk_flags: list[str]
    valid_until: datetime

    @field_validator("valid_until")
    @classmethod
    def aware(cls, value):
        return require_aware(value, "valid_until")

    @model_validator(mode="after")
    def citations_required(self):
        if self.hypothesis and not self.citation_refs:
            self.confidence = min(self.confidence, 0.2)
        return self


class SignalArtifactPayload(_Payload):
    signal: Literal["BUY", "SELL", "HOLD"]
    indicator_values: dict[str, float]
    strategy_version: str
    confidence: float = Field(ge=0, le=1)
    reason_code: str
    evidence_artifact_ids: list[str]
    data_snapshot_id: str


class RiskDecisionPayload(_Payload):
    decision: Literal["APPROVED", "APPROVED_WITH_CHANGES", "REJECTED"]
    approved_side: str | None
    approved_quantity: float = Field(ge=0)
    reason_codes: list[str]
    constraint_capsule_id: str
    policy_version: str


class OrderIntentPayload(_Payload):
    order_id: str
    side: Literal["BUY", "SELL"]
    quantity: float = Field(gt=0)
    symbol: str
    execution_constraints: dict[str, Any]
    source_signal_artifact: str
    source_risk_artifact: str
    source_constraint_capsule: str
    witness_commitment: str
    proof_receipt_reference: str


class ProposedIntentPayload(_Payload):
    order_id: str
    side: Literal["BUY", "SELL"]
    quantity: float = Field(gt=0)
    symbol: str
    # Optional only for reading pre-P0 persisted artifacts. New runtime paths
    # always populate it and P0 approval validation fails closed without it.
    limit_price: float | None = Field(default=None, gt=0)
    max_slippage_bps: int = Field(ge=0)
    source_signal_artifact: str
    source_risk_artifact: str
    source_constraint_capsule: str
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value):
        return require_aware(value, "expires_at")


ArtifactPayload = (
    MarketSnapshotPayload
    | ResearchArtifactPayload
    | SignalArtifactPayload
    | RiskDecisionPayload
    | ProposedIntentPayload
    | OrderIntentPayload
)


class FederatedArtifact(BaseModel):
    artifact_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    artifact_type: str
    schema_version: str = "1.0"
    task_id: str
    trace_id: str
    producer_agent_id: str
    producer_version: str
    payload: ArtifactPayload
    payload_digest: str = ""
    parent_artifact_ids: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    model_version: str
    tool_versions: dict[str, str] = Field(default_factory=dict)
    confidence: float = Field(ge=0, le=1)
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    privacy_label: Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
    disclosure_fields: list[str]
    producer_signature: str | None = None

    @field_validator("created_at", "expires_at")
    @classmethod
    def aware(cls, value, info):
        return require_aware(value, info.field_name)

    @model_validator(mode="after")
    def seal(self):
        if contains_forbidden_reasoning(self.payload.model_dump(mode="json")):
            raise ValueError("hidden reasoning/Chain-of-Thought is forbidden")
        expected = content_digest(self.payload)
        if self.payload_digest and self.payload_digest != expected:
            raise ValueError("payload_digest mismatch")
        self.payload_digest = expected
        return self

    def verify_integrity(self) -> bool:
        return self.payload_digest == content_digest(self.payload)

    def is_expired(self, now: datetime | None = None) -> bool:
        return (now or utc_now()) >= self.expires_at
