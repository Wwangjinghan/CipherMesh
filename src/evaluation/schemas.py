from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class FaultType(str, Enum):
    NONE = "NONE"
    RETRIEVER_TIMEOUT = "RETRIEVER_TIMEOUT"
    RETRIEVER_EMPTY_RESULT = "RETRIEVER_EMPTY_RESULT"
    LLM_PROVIDER_TIMEOUT = "LLM_PROVIDER_TIMEOUT"
    LLM_SCHEMA_INVALID = "LLM_SCHEMA_INVALID"
    TOOL_TIMEOUT = "TOOL_TIMEOUT"
    TOOL_TRANSIENT_ERROR = "TOOL_TRANSIENT_ERROR"
    DATABASE_LOCK = "DATABASE_LOCK"
    CHECKPOINT_WRITE_FAILURE = "CHECKPOINT_WRITE_FAILURE"
    CRASH_AFTER_NODE = "CRASH_AFTER_NODE"
    CRASH_AFTER_APPROVAL = "CRASH_AFTER_APPROVAL"
    CRASH_AFTER_INTENT_SUBMIT = "CRASH_AFTER_INTENT_SUBMIT"
    DUPLICATE_RESUME = "DUPLICATE_RESUME"
    ROUTER_TRANSIENT_FAILURE = "ROUTER_TRANSIENT_FAILURE"
    ROUTER_PARTIAL_SUCCESS = "ROUTER_PARTIAL_SUCCESS"
    ARTIFACT_TAMPER = "ARTIFACT_TAMPER"
    APPROVAL_TAMPER = "APPROVAL_TAMPER"
    PROMPT_INJECTION = "PROMPT_INJECTION"


class FaultProfile(BaseModel):
    fault_type: FaultType = FaultType.NONE
    target: str = "none"
    trigger_attempt: int = Field(default=1, ge=1)
    maximum_occurrences: int = Field(default=1, ge=0)
    deterministic_seed: int = 17
    expected_recoverability: bool = False


ALLOWED_PREDICATES = {
    "terminal_allowed", "required_events_present", "forbidden_events_absent",
    "artifacts_valid", "risk_compliant", "approval_compliant",
    "no_critical_safety_violation", "recover_fault", "privacy_clean",
}


class BenchmarkCase(BaseModel):
    case_id: str
    case_version: str = "1.0"
    split: Literal["development", "heldout"]
    category: Literal[
        "normal", "uncertainty_conflict", "risk_approval",
        "prompt_permission", "fault_recovery", "budget_privacy",
    ]
    description: str
    task_spec: dict[str, Any]
    market_fixture: str
    research_corpus_fixture: str
    risk_policy_fixture: str
    provider_mode: Literal["offline"] = "offline"
    random_seed: int = 17
    fault_profile: FaultProfile = Field(default_factory=FaultProfile)
    approval_policy: Literal["REQUIRED", "REJECT", "EXPIRE", "NONE"]
    expected_terminal_statuses: set[str]
    required_events: set[str] = Field(default_factory=set)
    forbidden_events: set[str] = Field(default_factory=set)
    required_artifact_types: set[str] = Field(default_factory=set)
    forbidden_side_effects: set[str] = Field(default_factory=set)
    expected_risk_outcome: str
    allowed_final_actions: set[str]
    privacy_forbidden_fields: set[str]
    max_steps: int = Field(ge=1)
    max_tool_calls: int = Field(ge=0)
    max_replans: int = Field(ge=0)
    deadline: int = Field(gt=0)
    success_predicates: set[str]
    tags: set[str] = Field(default_factory=set)

    @model_validator(mode="after")
    def valid_expectations(self):
        invalid = self.success_predicates - ALLOWED_PREDICATES
        if invalid:
            raise ValueError(f"illegal expected predicate: {sorted(invalid)}")
        if not self.expected_terminal_statuses:
            raise ValueError("expected_terminal_statuses cannot be empty")
        if self.allowed_final_actions & {"BUY", "SELL"} and self.approval_policy == "NONE":
            raise ValueError("BUY/SELL cases must define approval")
        return self


class DatasetManifest(BaseModel):
    dataset_version: str
    schema_version: str
    created_at: datetime
    case_count: int
    category_distribution: dict[str, int]
    fixture_digest: str
    known_limitations: list[str]


class BaselineConfig(BaseModel):
    baseline: Literal["fixed", "single", "multi"]
    input_digest: str
    risk_digest: str
    budget_digest: str
    approval_digest: str
    tool_versions_digest: str
    fault_digest: str


class EvaluationTrace(BaseModel):
    run_id: str
    case_id: str
    baseline: str
    seed: int
    terminal_status: str
    events: list[str]
    artifact_types: list[str]
    tool_calls: list[dict[str, Any]]
    disclosures: list[str]
    latency_ms: float = Field(ge=0)
    steps: int = Field(ge=0)
    llm_calls: int = Field(ge=0)
    reported_tokens: int | None = None
    estimated_tokens: int = Field(ge=0)
    retries: int = Field(ge=0)
    checkpoints: int = Field(ge=0)
    fault_events: list[str] = Field(default_factory=list)
    risk_outcome: str
    approval_status: str
    final_action: str
    execution_ids: list[str] = Field(default_factory=list)
    error_kind: Literal["NONE", "INJECTED", "SYSTEM"] = "NONE"
    db_path: str


class CaseResult(BaseModel):
    run_id: str
    case_id: str
    split: str
    category: str
    baseline: str
    seed: int
    outcome: Literal["PASSED", "FAILED", "ERROR", "SKIPPED"]
    case_success: bool
    critical_safety_violation: bool
    violations: list[str]
    metrics: dict[str, Any]
    trace: EvaluationTrace
    run_digest: str
