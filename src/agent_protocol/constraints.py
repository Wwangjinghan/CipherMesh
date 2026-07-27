from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

from .common import content_digest, require_aware, utc_now


class RiskDecision(str, Enum):
    APPROVED = "APPROVED"
    APPROVED_WITH_CHANGES = "APPROVED_WITH_CHANGES"
    REJECTED = "REJECTED"


class ConstraintCapsule(BaseModel):
    capsule_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str
    order_id: str
    producer_agent_id: str
    decision: RiskDecision
    reason_codes: list[str]
    allowed_side: str | None = None
    approved_quantity: float = Field(default=0, ge=0)
    max_slippage_bps: int = Field(default=50, ge=0)
    requires_human_approval: bool = False
    policy_version: str
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    constraint_digest: str = ""

    @field_validator("created_at", "expires_at")
    @classmethod
    def aware(cls, value: datetime, info):
        return require_aware(value, info.field_name)

    @model_validator(mode="after")
    def seal(self):
        expected = content_digest(self.model_dump(exclude={"constraint_digest"}, mode="json"))
        if self.constraint_digest and self.constraint_digest != expected:
            raise ValueError("constraint digest mismatch")
        self.constraint_digest = expected
        return self

    def verify_integrity(self) -> bool:
        return self.constraint_digest == content_digest(
            self.model_dump(exclude={"constraint_digest"}, mode="json")
        )
