from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from src.agent_protocol.common import require_aware, utc_now
from src.agent_protocol.errors import ProtocolError
from src.agent_protocol.tasks import MAX_DETERMINISTIC_SEED


STATE_SCHEMA_VERSION = "1.0"


class TaskStatus(str, Enum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    REPLANNING = "REPLANNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    WAITING_BATCH = "WAITING_BATCH"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    SUCCEEDED = "SUCCEEDED"
    SUCCEEDED_NO_ACTION = "SUCCEEDED_NO_ACTION"
    FAILED = "FAILED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    STEP_LIMIT_REACHED = "STEP_LIMIT_REACHED"


TERMINAL_STATUSES = {
    TaskStatus.REJECTED,
    TaskStatus.EXPIRED,
    TaskStatus.CANCELLED,
    TaskStatus.SUCCEEDED,
    TaskStatus.SUCCEEDED_NO_ACTION,
    TaskStatus.FAILED,
    TaskStatus.BUDGET_EXHAUSTED,
    TaskStatus.STEP_LIMIT_REACHED,
}


class SupervisorAction(str, Enum):
    FETCH_MARKET = "FETCH_MARKET"
    RUN_RESEARCH = "RUN_RESEARCH"
    RETRY_RESEARCH = "RETRY_RESEARCH"
    RUN_QUANT = "RUN_QUANT"
    RECHECK_QUANT = "RECHECK_QUANT"
    RESOLVE_CONFLICT = "RESOLVE_CONFLICT"
    RUN_RISK = "RUN_RISK"
    APPLY_RISK_REVISION = "APPLY_RISK_REVISION"
    REQUEST_APPROVAL = "REQUEST_APPROVAL"
    GENERATE_PROOF = "GENERATE_PROOF"
    SUBMIT_INTENT = "SUBMIT_INTENT"
    SETTLE_EXECUTION = "SETTLE_EXECUTION"
    WAIT = "WAIT"
    TERMINATE_NO_ACTION = "TERMINATE_NO_ACTION"
    TERMINATE_REJECTED = "TERMINATE_REJECTED"
    TERMINATE_FAILED = "TERMINATE_FAILED"


ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.CREATED: {TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.EXPIRED},
    TaskStatus.RUNNING: {
        TaskStatus.REPLANNING, TaskStatus.WAITING_APPROVAL, TaskStatus.WAITING_BATCH,
        TaskStatus.REJECTED,
        TaskStatus.EXPIRED, TaskStatus.CANCELLED, TaskStatus.SUCCEEDED,
        TaskStatus.SUCCEEDED_NO_ACTION, TaskStatus.FAILED,
        TaskStatus.BUDGET_EXHAUSTED, TaskStatus.STEP_LIMIT_REACHED,
    },
    TaskStatus.REPLANNING: {
        TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.BUDGET_EXHAUSTED,
        TaskStatus.STEP_LIMIT_REACHED, TaskStatus.EXPIRED, TaskStatus.CANCELLED,
    },
    TaskStatus.WAITING_APPROVAL: {
        TaskStatus.APPROVED, TaskStatus.REJECTED, TaskStatus.EXPIRED,
        TaskStatus.CANCELLED,
    },
    TaskStatus.APPROVED: {
        TaskStatus.RUNNING, TaskStatus.EXPIRED, TaskStatus.CANCELLED,
        TaskStatus.FAILED, TaskStatus.BUDGET_EXHAUSTED,
        TaskStatus.STEP_LIMIT_REACHED,
    },
    TaskStatus.WAITING_BATCH: {
        TaskStatus.SUCCEEDED, TaskStatus.EXPIRED, TaskStatus.CANCELLED,
        TaskStatus.FAILED,
    },
}


def validate_transition(current: TaskStatus, target: TaskStatus) -> None:
    if current in TERMINAL_STATUSES:
        raise ProtocolError("TASK_ALREADY_TERMINAL", current.value)
    if target not in ALLOWED_TRANSITIONS.get(current, set()):
        raise ProtocolError(
            "INVALID_STATE_TRANSITION", f"{current.value} -> {target.value}"
        )


class RuntimeErrorRecord(BaseModel):
    error_code: str
    node: str
    retryable: bool
    summary: str
    occurred_at: datetime = Field(default_factory=utc_now)


class CipherMeshState(BaseModel):
    model_config = {"extra": "forbid"}

    state_schema_version: str = STATE_SCHEMA_VERSION
    task_id: str
    trace_id: str
    thread_id: str
    task_spec_snapshot: dict[str, Any]
    current_status: TaskStatus = TaskStatus.CREATED
    current_node: str = "START"
    next_allowed_actions: list[SupervisorAction] = Field(default_factory=list)
    market_artifact_id: str | None = None
    research_artifact_ids: list[str] = Field(default_factory=list)
    signal_artifact_id: str | None = None
    risk_artifact_id: str | None = None
    constraint_capsule_id: str | None = None
    proposed_intent_artifact_id: str | None = None
    approval_request_id: str | None = None
    approval_status: str | None = None
    proof_receipt_ref: str | None = None
    settlement_id: str | None = None
    execution_job_ids: list[str] = Field(default_factory=list)
    final_receipt_ids: list[str] = Field(default_factory=list)
    step_count: int = Field(default=0, ge=0)
    replan_count: int = Field(default=0, ge=0)
    research_retry_count: int = Field(default=0, ge=0)
    quant_recheck_count: int = Field(default=0, ge=0)
    risk_revision_count: int = Field(default=0, ge=0)
    tool_budget_used: int = Field(default=0, ge=0)
    token_budget_used: int = Field(default=0, ge=0)
    deterministic_seed: int = Field(
        default=17, ge=0, le=MAX_DETERMINISTIC_SEED
    )
    error_history: list[RuntimeErrorRecord] = Field(default_factory=list)
    event_sequence: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    deadline: datetime
    planner_reason_code: str | None = None
    conflict_detected: bool = False
    needs_quant_recheck: bool = False
    research_sufficient: bool | None = None
    risk_decision: str | None = None
    signal_decision: str | None = None
    selected_action: SupervisorAction | None = None
    layer2_intent_id: str | None = None
    runtime_config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_seed(cls, value):
        if isinstance(value, dict) and "deterministic_seed" not in value:
            snapshot = value.get("task_spec_snapshot") or {}
            config = value.get("runtime_config") or {}
            seed = snapshot.get(
                "deterministic_seed",
                config.get("deterministic_seed", config.get("random_seed", 17)),
            )
            value = {**value, "deterministic_seed": seed}
        return value

    @field_validator("created_at", "updated_at", "deadline")
    @classmethod
    def aware(cls, value: datetime, info):
        return require_aware(value, info.field_name)

    @model_validator(mode="after")
    def supported_version(self) -> "CipherMeshState":
        if self.state_schema_version != STATE_SCHEMA_VERSION:
            raise ProtocolError(
                "CHECKPOINT_INCOMPATIBLE", self.state_schema_version
            )
        if self.thread_id != self.task_id:
            raise ValueError("thread_id must map one-to-one to task_id")
        return self

    def transition(self, target: TaskStatus) -> None:
        validate_transition(self.current_status, target)
        self.current_status = target
        self.updated_at = utc_now()

    def assert_resumable(self) -> None:
        if self.current_status in TERMINAL_STATUSES:
            raise ProtocolError("TASK_ALREADY_TERMINAL", self.current_status.value)
        if utc_now() >= self.deadline:
            raise ProtocolError("TASK_EXPIRED", self.task_id)
