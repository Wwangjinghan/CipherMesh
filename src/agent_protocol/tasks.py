from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from .common import require_aware, utc_now
from .errors import ProtocolError


MAX_DETERMINISTIC_SEED = 2_147_483_647


class TaskSpec(BaseModel):
    task_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    objective: str = Field(min_length=1)
    market: str
    symbol: str
    input_artifact_ids: list[str] = Field(default_factory=list)
    allowed_agents: set[str]
    allowed_tools: set[str]
    max_steps: int = Field(default=12, ge=1)
    tool_budget: int = Field(default=12, ge=0)
    token_budget: int = Field(default=0, ge=0)
    deterministic_seed: int = Field(
        default=17, ge=0, le=MAX_DETERMINISTIC_SEED
    )
    originating_principal_id: str = Field(default="demo-principal", min_length=1)
    required_approver_id: str = Field(default="test-operator", min_length=1)
    coordination_batch_id: str | None = None
    deadline: datetime
    required_outputs: set[str]
    success_criteria: list[str]
    created_at: datetime = Field(default_factory=utc_now)
    schema_version: str = "1.0"

    @field_validator("deadline", "created_at")
    @classmethod
    def aware(cls, value: datetime, info):
        return require_aware(value, info.field_name)

    def ensure_active(self, now: datetime | None = None) -> None:
        if (now or utc_now()) >= self.deadline:
            raise ProtocolError("TASK_EXPIRED", "task deadline has passed")
