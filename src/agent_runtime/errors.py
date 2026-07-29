from __future__ import annotations

from dataclasses import dataclass


RETRYABLE_ERROR_CODES = {
    "LLM_PROVIDER_UNAVAILABLE",
    "RESEARCH_PROVIDER_ERROR",
    "RETRIEVER_TEMPORARY_FAILURE",
    "TOOL_TIMEOUT",
    "DATABASE_LOCKED",
    "SCHEMA_GENERATION_RETRYABLE",
}

NON_RETRYABLE_ERROR_CODES = {
    "TOOL_NOT_ALLOWED",
    "TASK_SCOPE_DENIED",
    "ARTIFACT_TAMPERED",
    "TASK_EXPIRED",
    "RISK_NOT_APPROVED",
    "APPROVAL_REJECTED",
    "APPROVAL_DIGEST_MISMATCH",
    "INVALID_STATE_TRANSITION",
    "BUDGET_EXHAUSTED",
    "STEP_LIMIT_REACHED",
    "PLANNER_ACTION_DENIED",
}


@dataclass(frozen=True)
class ErrorClassification:
    error_code: str
    retryable: bool


def classify_error(error_code: str) -> ErrorClassification:
    return ErrorClassification(
        error_code=error_code,
        retryable=error_code in RETRYABLE_ERROR_CODES,
    )
