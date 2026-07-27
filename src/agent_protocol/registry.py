from __future__ import annotations

import inspect
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

from .artifacts import FederatedArtifact
from .common import content_digest
from .constraints import ConstraintCapsule, RiskDecision
from .errors import ProtocolError
from .manifests import AgentManifest
from .store import ArtifactStore
from .tasks import TaskSpec


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    version: str
    description: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel] | None
    required_scopes: set[str]
    accepted_artifact_types: set[str]
    timeout_seconds: float
    side_effect_level: str
    idempotency_required: bool
    handler: Callable[..., Any]


class ToolRegistry:
    def __init__(self, store: ArtifactStore) -> None:
        self.store = store
        self.tools: dict[str, ToolDefinition] = {}
        self._task_usage: dict[str, int] = {}
        self._agent_usage: dict[tuple[str, str], int] = {}

    def register(self, tool: ToolDefinition) -> None:
        if tool.name in self.tools:
            raise ProtocolError("TOOL_CONFLICT", tool.name)
        self.tools[tool.name] = tool

    def validate_manifest(self, manifest: AgentManifest) -> None:
        missing = manifest.allowed_tools - self.tools.keys()
        if missing:
            raise ProtocolError("TOOL_NOT_REGISTERED", str(sorted(missing)))

    async def invoke(self, *, tool_name: str, caller: AgentManifest, task: TaskSpec,
                     arguments: dict[str, Any],
                     input_artifacts: list[FederatedArtifact] | None = None,
                     capsule: ConstraintCapsule | None = None) -> Any:
        started = time.perf_counter()
        created = int(time.time() * 1000)
        invocation_id = str(uuid.uuid4())
        error: ProtocolError | None = None
        outcome_result: Any = None
        tool = self.tools.get(tool_name)
        try:
            task.ensure_active()
            task_usage = self._task_usage.get(task.task_id, 0)
            if task_usage >= task.tool_budget:
                raise ProtocolError(
                    "TOOL_BUDGET_EXCEEDED",
                    f"task {task.task_id} exhausted its tool budget",
                )
            agent_usage_key = (task.task_id, caller.agent_id)
            agent_usage = self._agent_usage.get(agent_usage_key, 0)
            if agent_usage >= min(task.max_steps, caller.max_steps):
                raise ProtocolError(
                    "MAX_STEPS_EXCEEDED",
                    f"agent {caller.agent_id} exhausted its step budget",
                )
            if tool is None:
                raise ProtocolError("TOOL_NOT_REGISTERED", tool_name)
            if caller.agent_id not in task.allowed_agents:
                raise ProtocolError("AGENT_NOT_ALLOWED", caller.agent_id)
            if tool_name not in caller.allowed_tools:
                raise ProtocolError("TOOL_NOT_ALLOWED", tool_name)
            if tool_name not in task.allowed_tools:
                raise ProtocolError("TASK_SCOPE_DENIED", tool_name)
            if not tool.required_scopes.issubset(caller.capabilities):
                raise ProtocolError("SCOPE_DENIED", tool_name)
            artifacts = input_artifacts or []
            for artifact in artifacts:
                if not artifact.verify_integrity():
                    raise ProtocolError("ARTIFACT_TAMPERED", artifact.artifact_id)
                if artifact.is_expired():
                    raise ProtocolError("ARTIFACT_EXPIRED", artifact.artifact_id)
                if artifact.task_id != task.task_id or artifact.trace_id != task.trace_id:
                    raise ProtocolError(
                        "ARTIFACT_TASK_MISMATCH",
                        f"{artifact.artifact_id} does not belong to this task trace",
                    )
                if artifact.artifact_type not in caller.accepted_artifact_types:
                    raise ProtocolError(
                        "ARTIFACT_TYPE_INVALID",
                        f"{caller.agent_id} cannot consume {artifact.artifact_type}",
                    )
                if (tool.accepted_artifact_types and
                        artifact.artifact_type not in tool.accepted_artifact_types):
                    raise ProtocolError("ARTIFACT_TYPE_INVALID", artifact.artifact_type)
            if tool_name == "intent.submit":
                self._validate_intent(arguments, task, artifacts, capsule)
            try:
                parsed = tool.input_schema.model_validate(arguments)
            except ValidationError as exc:
                raise ProtocolError("TOOL_INPUT_INVALID", str(exc)) from exc
            self._task_usage[task.task_id] = task_usage + 1
            self._agent_usage[agent_usage_key] = agent_usage + 1
            result = tool.handler(parsed, artifacts)
            if inspect.isawaitable(result):
                result = await result
            if tool.output_schema is not None:
                result = tool.output_schema.model_validate(result)
            outcome_result = result
            return result
        except ProtocolError as exc:
            error = exc
            raise
        finally:
            if tool is not None:
                await self.store.record_invocation(
                    invocation_id=invocation_id, task_id=task.task_id,
                    trace_id=task.trace_id, caller_agent=caller.agent_id,
                    tool_name=tool.name, tool_version=tool.version,
                    arguments_digest=content_digest(_redact(arguments)),
                    result_artifact_id=(
                        outcome_result.artifact_id
                        if isinstance(outcome_result, FederatedArtifact) else None
                    ),
                    result_summary=(
                        type(outcome_result).__name__
                        if outcome_result is not None else None
                    ),
                    permission_result="DENIED" if error else "ALLOWED",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    status="FAILED" if error else "COMPLETED",
                    error_code=error.code if error else None, created_at=created,
                )

    @staticmethod
    def _validate_intent(arguments, task, artifacts, capsule):
        if capsule is None:
            raise ProtocolError("CONSTRAINT_MISSING", "constraint capsule required")
        if capsule.requires_human_approval:
            raise ProtocolError(
                "HUMAN_APPROVAL_REQUIRED",
                "HITL approval is outside the current phase",
            )
        if not capsule.verify_integrity() or capsule.task_id != task.task_id:
            raise ProtocolError("CONSTRAINT_MISMATCH", "capsule/task mismatch")
        if capsule.expires_at <= __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc):
            raise ProtocolError("CONSTRAINT_EXPIRED", capsule.capsule_id)
        if capsule.decision not in {
            RiskDecision.APPROVED, RiskDecision.APPROVED_WITH_CHANGES
        }:
            raise ProtocolError("RISK_NOT_APPROVED", capsule.decision.value)
        side, qty = arguments.get("side"), float(arguments.get("quantity", 0))
        if arguments.get("order_id") != capsule.order_id:
            raise ProtocolError("CONSTRAINT_MISMATCH", "capsule/order mismatch")
        if side != capsule.allowed_side or qty > capsule.approved_quantity:
            raise ProtocolError("CONSTRAINT_VIOLATION", "side or quantity exceeds approval")


def _redact(value: Any) -> Any:
    sensitive = {"api_key", "private_key", "mnemonic", "secret", "token", "prompt"}
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if k.lower() in sensitive else _redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value
