from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from src.agent_protocol.artifacts import (
    FederatedArtifact, OrderIntentPayload, ProposedIntentPayload,
)
from src.agent_protocol.common import content_digest, utc_now
from src.agent_protocol.constraints import RiskDecision
from src.agent_protocol.errors import ProtocolError
from src.config import load_settings
from src.crypto_governance.approval import deployment_domain, prepare_signed_approval
from src.agent_protocol.roles import (
    build_registry, envelope, manifests, quant_agent, research_agent, risk_agent,
)
from src.agent_protocol.store import ArtifactStore, FederatedArtifactRow
from src.agent_protocol.tasks import TaskSpec
from src.agents.orchestrator import orchestrator as legacy_orchestrator
from src.layer2_cow.db import get_session, init_db
from src.layer2_cow.engine import BatchAuctionEngine
from src.layer2_cow.lifecycle import (
    execution_job_detail, lifecycle_by_trace, load_unsettled_intents,
    persist_batch_and_execution_jobs,
)
from src.layer2_cow.models import Batch, Intent
from src.layer3_stealth.worker import ExecutionWorker
from sqlalchemy import select

from .models import (
    ApprovalDecision, ApprovalRequest, ApprovalStatus, OperatorAuthorizer,
    SignatureMode,
)
from .errors import classify_error
from .planner import (
    DeterministicSupervisorPlanner, SupervisorStateSummary,
)
from .state import (
    CipherMeshState, RuntimeErrorRecord, SupervisorAction, TERMINAL_STATUSES,
    TaskStatus,
)
from .store import RuntimeStore, SqliteLangGraphSaver


class _GraphState(TypedDict):
    runtime_state: dict[str, Any]


ALL_ACTIONS = set(SupervisorAction)


class DynamicAgentRuntime:
    """Bounded dynamic LangGraph runtime with durable approval and recovery."""

    def __init__(self, planner=None, operator_authorizer=None, clock=None) -> None:
        self.store = RuntimeStore(clock=clock)
        self.artifacts = ArtifactStore()
        self.planner = planner or DeterministicSupervisorPlanner()
        self.operator_authorizer = operator_authorizer or OperatorAuthorizer()
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(_GraphState)
        graph.add_node("supervisor_plan", self._plan_node)
        for action in SupervisorAction:
            graph.add_node(action.value, self._action_node(action))
        graph.set_entry_point("supervisor_plan")
        graph.add_conditional_edges(
            "supervisor_plan",
            lambda value: value["runtime_state"]["selected_action"],
            {action.value: action.value for action in SupervisorAction},
        )
        for action in SupervisorAction:
            graph.add_edge(action.value, END)
        return graph.compile(checkpointer=SqliteLangGraphSaver())

    async def _plan_node(self, value: _GraphState):
        state = CipherMeshState.model_validate(value["runtime_state"])
        decision = self.planner.plan(
            SupervisorStateSummary.from_state(state), ALL_ACTIONS
        )
        state.selected_action = decision.selected_action
        state.planner_reason_code = decision.reason_code
        state.next_allowed_actions = sorted(ALL_ACTIONS, key=lambda a: a.value)
        return {"runtime_state": state.model_dump(mode="json")}

    def _action_node(self, action: SupervisorAction):
        async def node(value: _GraphState):
            state = CipherMeshState.model_validate(value["runtime_state"])
            if state.selected_action != action:
                raise ProtocolError("PLANNER_ACTION_DENIED", action.value)
            state = await self._execute_action(state, action)
            return {"runtime_state": state.model_dump(mode="json")}
        return node

    async def create_task(
        self, *, symbol: str = "BTC/USDT", scenario: str = "NATURAL",
        equity: float = 10_000, risk_cap: float = .1,
        requested_quantity: float | None = None, max_steps: int = 32,
        tool_budget: int = 20, token_budget: int = 0, max_replans: int = 3,
        max_research_retries: int = 2, max_quant_rechecks: int = 2,
        max_risk_revisions: int = 2, research_failure_policy: str = "FAIL",
        force_low_research: bool = False, force_conflict: bool = False,
        conflict_resolution: str = "QUANT", persistent_conflict: bool = False,
        pause_after: str | None = None,
        execute: bool = True, deterministic_seed: int = 17,
        random_seed: int | None = None,
        originating_principal_id: str = "demo-principal",
        required_approver_id: str = "test-operator",
        coordination_batch_id: str | None = None,
        order_limit_price: float | None = None,
        task_id: str | None = None,
        trace_id: str | None = None,
    ) -> CipherMeshState:
        await init_db()
        # ``random_seed`` remains a direct-call compatibility alias. New API
        # requests and persisted state use the more explicit canonical name.
        if random_seed is not None:
            deterministic_seed = random_seed
        agents = manifests()
        identity = {}
        if task_id is not None:
            identity["task_id"] = task_id
        if trace_id is not None:
            identity["trace_id"] = trace_id
        task = TaskSpec(
            **identity,
            objective=f"Dynamically evaluate bounded {symbol} trade",
            market="spot", symbol=symbol,
            allowed_agents={m.agent_id for m in agents.values()},
            allowed_tools={
                "market_data.read", "research.search", "quant.indicators",
                "risk.evaluate", "intent.submit", "lifecycle.query",
            },
            max_steps=max_steps, tool_budget=tool_budget,
            token_budget=token_budget,
            deterministic_seed=deterministic_seed,
            originating_principal_id=originating_principal_id,
            required_approver_id=required_approver_id,
            coordination_batch_id=coordination_batch_id,
            required_outputs={"risk.decision", "intent.proposed"},
            success_criteria=["human approval before side effects"],
            deadline=utc_now() + timedelta(minutes=10),
        )
        snapshot = task.model_dump(mode="json")
        snapshot["max_replans"] = max_replans
        state = CipherMeshState(
            task_id=task.task_id, trace_id=task.trace_id,
            thread_id=task.task_id, task_spec_snapshot=snapshot,
            deadline=task.deadline,
            deterministic_seed=task.deterministic_seed,
            runtime_config={
                "scenario": scenario, "equity": equity, "risk_cap": risk_cap,
                "requested_quantity": requested_quantity,
                "max_research_retries": max_research_retries,
                "max_quant_rechecks": max_quant_rechecks,
                "max_risk_revisions": max_risk_revisions,
                "research_failure_policy": research_failure_policy,
                "force_low_research": force_low_research,
                "force_conflict": force_conflict,
                "conflict_resolution": conflict_resolution,
                "persistent_conflict": persistent_conflict,
                "conflict_injected": False, "execute": execute,
                "pause_after": pause_after, "pause_consumed": False,
                "order_limit_price": order_limit_price,
            },
        )
        await self.store.create_task(state)
        state.transition(TaskStatus.RUNNING)
        await self.store.save_state(state)
        await self.store.checkpoint(state, "START")
        return await self.advance(state)

    async def advance(self, state: CipherMeshState) -> CipherMeshState:
        while state.current_status not in TERMINAL_STATUSES:
            if state.current_status in {
                TaskStatus.WAITING_APPROVAL, TaskStatus.WAITING_BATCH,
            }:
                break
            state.assert_resumable()
            config = {"configurable": {
                "thread_id": state.thread_id, "checkpoint_ns": "ciphermesh-v1"
            }}
            result = await self.graph.ainvoke(
                {"runtime_state": state.model_dump(mode="json")}, config=config
            )
            state = CipherMeshState.model_validate(result["runtime_state"])
            if (
                state.runtime_config.get("pause_after") == state.current_node
                and not state.runtime_config.get("pause_consumed")
            ):
                state.runtime_config["pause_consumed"] = True
                await self.store.save_state(state)
                await self.store.checkpoint(state, "TEST_PROCESS_EXIT_BOUNDARY")
                break
        return state

    async def resume(self, task_id: str) -> CipherMeshState:
        await init_db()
        state = await self.store.latest_checkpoint(task_id)
        if (
            state.current_status == TaskStatus.WAITING_BATCH
            and self._task(state).coordination_batch_id
        ):
            raise ProtocolError(
                "COORDINATION_REQUIRED",
                "coordinated intents must be settled through their shared batch",
            )
        approval = None
        if state.approval_request_id:
            approval = await self.store.get_approval(task_id)
            if approval.status == ApprovalStatus.EXPIRED:
                raise ProtocolError(
                    "APPROVAL_EXPIRED", approval.approval_request_id
                )
        try:
            state.assert_resumable()
        except ProtocolError as exc:
            if exc.code != "TASK_EXPIRED":
                raise
            state.transition(TaskStatus.EXPIRED)
            await self.store.append_event(
                state, "TASK_FAILED", reason_code="TASK_EXPIRED",
                dedupe_key="TASK_FAILED:TASK_EXPIRED",
            )
            await self.store.save_state(state)
            await self.store.checkpoint(state, "EXPIRED")
            return state
        if approval is not None:
            state.approval_status = approval.status.value
            if approval.status == ApprovalStatus.APPROVED:
                if state.current_status == TaskStatus.WAITING_APPROVAL:
                    state.transition(TaskStatus.APPROVED)
                    state.transition(TaskStatus.RUNNING)
            elif approval.status == ApprovalStatus.REJECTED:
                if state.current_status == TaskStatus.WAITING_APPROVAL:
                    state.transition(TaskStatus.REJECTED)
                    await self.store.save_state(state)
                    return state
        await self.store.append_event(
            state, "TASK_RESUMED",
            dedupe_key=f"TASK_RESUMED:{state.event_sequence + 1}",
        )
        try:
            await self._validate_resume_inputs(state)
        except ProtocolError as exc:
            state.transition(
                TaskStatus.EXPIRED
                if exc.code in {"CONSTRAINT_EXPIRED", "APPROVAL_EXPIRED"}
                else TaskStatus.FAILED
            )
            await self.store.append_event(
                state, "TASK_FAILED", reason_code=exc.code,
                dedupe_key=f"TASK_FAILED:{exc.code}",
            )
            await self.store.save_state(state)
            await self.store.checkpoint(state, "RESUME_VALIDATION_FAILED")
            return state
        await self.store.save_state(state)
        return await self.advance(state)

    async def approve(
        self, task_id: str, decision: ApprovalDecision,
    ) -> CipherMeshState:
        await init_db()
        state = await self.store.load_state(task_id)
        if state.current_status != TaskStatus.WAITING_APPROVAL:
            request = await self.store.get_approval(task_id)
            if (
                request.binding_schema_version != "1.0"
                and request.required_approver_id != decision.operator_id
            ):
                raise ProtocolError(
                    "APPROVAL_PRINCIPAL_MISMATCH",
                    "operator is not authorised for this approval request",
                )
            if request.status == ApprovalStatus.EXPIRED:
                raise ProtocolError(
                    "APPROVAL_EXPIRED", request.approval_request_id
                )
            if request.signature_mode == SignatureMode.EIP712_V1:
                await self.store.resolve_approval(
                    task_id, decision, self.operator_authorizer
                )
                return state
            if (
                request.status == decision.decision
                and request.resolved_by == decision.operator_id
            ):
                return state
            raise ProtocolError("APPROVAL_REQUIRED", state.current_status.value)
        if decision.decision == ApprovalStatus.APPROVED:
            pending = await self.store.get_approval(task_id)
            if pending.approval_request_id != decision.approval_request_id:
                raise ProtocolError(
                    "APPROVAL_NOT_FOUND", decision.approval_request_id
                )
            await self._verify_approval_digest(state, pending)
        try:
            request, _idempotent = await self.store.resolve_approval(
                task_id, decision, self.operator_authorizer
            )
        except ProtocolError as exc:
            if exc.code == "APPROVAL_EXPIRED":
                state.transition(TaskStatus.EXPIRED)
                state.approval_status = ApprovalStatus.EXPIRED.value
                await self.store.append_event(
                    state, "APPROVAL_EXPIRED",
                    dedupe_key=f"APPROVAL_EXPIRED:{decision.approval_request_id}",
                )
                await self.store.save_state(state)
                await self.store.checkpoint(state, "APPROVAL_EXPIRED")
            raise
        if request.status == ApprovalStatus.APPROVED:
            await self._verify_approval_digest(state, request)
        state.approval_status = request.status.value
        if request.status == ApprovalStatus.APPROVED:
            state.transition(TaskStatus.APPROVED)
            await self.store.append_event(
                state, "APPROVAL_GRANTED",
                reason_code=request.resolution_reason_code,
                dedupe_key=f"APPROVAL_GRANTED:{request.approval_request_id}",
            )
            state.transition(TaskStatus.RUNNING)
        else:
            state.transition(TaskStatus.REJECTED)
            await self.store.append_event(
                state, "APPROVAL_REJECTED",
                reason_code=request.resolution_reason_code,
                dedupe_key=f"APPROVAL_REJECTED:{request.approval_request_id}",
            )
        await self.store.save_state(state)
        await self.store.checkpoint(state, "APPROVAL_RESOLVED")
        return state if state.current_status in TERMINAL_STATUSES else await self.advance(state)

    async def cancel(self, task_id: str) -> CipherMeshState:
        state = await self.store.load_state(task_id)
        state.transition(TaskStatus.CANCELLED)
        await self.store.append_event(state, "TASK_CANCELLED", dedupe_key="TASK_CANCELLED")
        await self.store.save_state(state)
        await self.store.checkpoint(state, "CANCELLED")
        return state

    async def _execute_action(
        self, state: CipherMeshState, action: SupervisorAction,
    ) -> CipherMeshState:
        try:
            await self.store.reserve_budget(
                state.task_id, steps=1,
                replans=1 if action == SupervisorAction.RESOLVE_CONFLICT else 0,
            )
        except ProtocolError as exc:
            target = (
                TaskStatus.EXPIRED if exc.code == "TASK_EXPIRED"
                else TaskStatus.STEP_LIMIT_REACHED
                if exc.code == "STEP_LIMIT_REACHED"
                else TaskStatus.BUDGET_EXHAUSTED
            )
            state.transition(target)
            await self.store.append_event(
                state, "TASK_FAILED", reason_code=exc.code,
                dedupe_key=f"TASK_FAILED:{exc.code}",
            )
            await self.store.save_state(state)
            await self.store.checkpoint(state, action.value)
            return state
        state.current_node = action.value
        await self.store.append_event(
            state, "NODE_STARTED", node_name=action.value,
            dedupe_key=f"NODE_STARTED:{action.value}:{state.step_count + 1}",
        )
        journal, reused = await self.store.start_journal(
            state.task_id, action.value, self._journal_inputs(state, action)
        )
        if reused and journal.output_state_json:
            restored = CipherMeshState.model_validate_json(journal.output_state_json)
            return restored
        output_ids: list[str] = []
        try:
            output_ids = await self._run_action(state, action)
        except ProtocolError as exc:
            tool_actions = {
                SupervisorAction.FETCH_MARKET, SupervisorAction.RUN_RESEARCH,
                SupervisorAction.RETRY_RESEARCH, SupervisorAction.RUN_QUANT,
                SupervisorAction.RECHECK_QUANT, SupervisorAction.RUN_RISK,
                SupervisorAction.SUBMIT_INTENT,
            }
            if action in tool_actions:
                await self.store.append_event(
                    state, "TOOL_DENIED", reason_code=exc.code,
                    node_name=action.value,
                    dedupe_key=f"TOOL_DENIED:{journal.journal_id}",
                )
            classification = classify_error(exc.code)
            state.error_history.append(RuntimeErrorRecord(
                error_code=exc.code, node=action.value,
                retryable=classification.retryable,
                summary=str(exc)[:240],
            ))
            if exc.code == "TASK_EXPIRED":
                state.transition(TaskStatus.EXPIRED)
            else:
                state.transition(TaskStatus.FAILED)
            await self.store.append_event(
                state, "TASK_FAILED", reason_code=exc.code,
                node_name=action.value,
                dedupe_key=f"TASK_FAILED:{action.value}:{journal.journal_id}",
            )
        else:
            if action in {
                SupervisorAction.FETCH_MARKET, SupervisorAction.RUN_RESEARCH,
                SupervisorAction.RETRY_RESEARCH, SupervisorAction.RUN_QUANT,
                SupervisorAction.RECHECK_QUANT, SupervisorAction.RUN_RISK,
                SupervisorAction.SUBMIT_INTENT,
            }:
                await self.store.append_event(
                    state, "TOOL_ALLOWED", node_name=action.value,
                    dedupe_key=f"TOOL_ALLOWED:{journal.journal_id}",
                )
        await self.store.append_event(
            state, "NODE_COMPLETED", node_name=action.value,
            artifact_ids=output_ids,
            dedupe_key=f"NODE_COMPLETED:{journal.journal_id}",
        )
        await self.store.save_state(state)
        await self.store.checkpoint(state, action.value)
        await self.store.complete_journal(journal.journal_id, state, output_ids)
        return state

    async def _run_action(
        self, state: CipherMeshState, action: SupervisorAction,
    ) -> list[str]:
        registry = build_registry(self.artifacts)
        agents = manifests()
        task = self._task(state)
        if action == SupervisorAction.FETCH_MARKET:
            await self.store.reserve_budget(state.task_id, tools=1)
            payload = await registry.invoke(
                tool_name="market_data.read", caller=agents["supervisor"],
                task=task,
                arguments={
                    "symbol": task.symbol, "window": 20,
                    "scenario": state.runtime_config["scenario"],
                    "random_seed": state.deterministic_seed,
                },
            )
            artifact = envelope(
                artifact_type="market.snapshot", task=task,
                producer=agents["supervisor"], payload=payload, parents=[],
            )
            await self.artifacts.save_artifact(artifact)
            state.market_artifact_id = artifact.artifact_id
            await self.store.append_event(
                state, "ARTIFACT_CREATED", artifact_ids=[artifact.artifact_id],
                dedupe_key=f"ARTIFACT_CREATED:{artifact.artifact_id}",
            )
            return [artifact.artifact_id]
        if action in {SupervisorAction.RUN_RESEARCH, SupervisorAction.RETRY_RESEARCH}:
            await self.store.reserve_budget(state.task_id, tools=1)
            market = await self.artifacts.get_artifact(state.market_artifact_id)
            artifact = await research_agent(
                task, registry, self.artifacts, agents["research"], market
            )
            state.research_artifact_ids.append(artifact.artifact_id)
            sufficient = bool(
                artifact.payload.citation_refs
                and artifact.payload.confidence >= float(
                    state.runtime_config.get("research_threshold", .5)
                )
            )
            if state.runtime_config.get("force_low_research"):
                sufficient = False
            state.research_sufficient = sufficient
            if action == SupervisorAction.RETRY_RESEARCH:
                state.research_retry_count += 1
                await self.store.append_event(
                    state, "REPLAN_REQUESTED",
                    reason_code="RESEARCH_INSUFFICIENT",
                    dedupe_key=f"RESEARCH_RETRY:{state.research_retry_count}",
                )
                if not sufficient and state.research_retry_count >= int(
                    state.runtime_config["max_research_retries"]
                ):
                    if state.runtime_config["research_failure_policy"] == "PURE_QUANT":
                        state.research_sufficient = True
                        state.planner_reason_code = "RESEARCH_DEGRADED_TO_PURE_QUANT"
                    else:
                        state.transition(TaskStatus.FAILED)
                        await self.store.append_event(
                            state, "TASK_FAILED",
                            reason_code="RESEARCH_RETRY_EXHAUSTED",
                            dedupe_key="TASK_FAILED:RESEARCH_RETRY_EXHAUSTED",
                        )
            return [artifact.artifact_id]
        if action in {SupervisorAction.RUN_QUANT, SupervisorAction.RECHECK_QUANT}:
            await self.store.reserve_budget(state.task_id, tools=1)
            market = await self.artifacts.get_artifact(state.market_artifact_id)
            research = await self.artifacts.get_artifact(state.research_artifact_ids[-1])
            artifact = await quant_agent(
                task, registry, self.artifacts, agents["quant"], market, research
            )
            state.signal_artifact_id = artifact.artifact_id
            state.signal_decision = artifact.payload.signal
            if action == SupervisorAction.RECHECK_QUANT:
                state.quant_recheck_count += 1
                state.needs_quant_recheck = False
            if (
                state.runtime_config.get("force_conflict")
                and (
                    state.runtime_config.get("persistent_conflict")
                    or not state.runtime_config.get("conflict_injected")
                )
            ):
                state.conflict_detected = True
                state.runtime_config["conflict_injected"] = True
                await self.store.append_event(
                    state, "CONFLICT_DETECTED",
                    reason_code="FORCED_STRUCTURED_CONFLICT",
                    dedupe_key="CONFLICT_DETECTED:1",
                )
            return [artifact.artifact_id]
        if action == SupervisorAction.RESOLVE_CONFLICT:
            state.transition(TaskStatus.REPLANNING)
            state.replan_count += 1
            if state.quant_recheck_count >= int(state.runtime_config["max_quant_rechecks"]):
                state.transition(TaskStatus.FAILED)
                await self.store.append_event(
                    state, "TASK_FAILED", reason_code="CONFLICT_RETRY_EXHAUSTED",
                    dedupe_key="TASK_FAILED:CONFLICT_RETRY_EXHAUSTED",
                )
            else:
                state.signal_artifact_id = None
                state.signal_decision = None
                state.conflict_detected = False
                state.needs_quant_recheck = True
                if state.runtime_config.get("conflict_resolution") == "RESEARCH":
                    state.research_sufficient = False
                state.transition(TaskStatus.RUNNING)
            return []
        if action == SupervisorAction.RUN_RISK:
            await self.store.reserve_budget(state.task_id, tools=1)
            market = await self.artifacts.get_artifact(state.market_artifact_id)
            signal = await self.artifacts.get_artifact(state.signal_artifact_id)
            risk, capsule = await risk_agent(
                task, registry, self.artifacts, agents["risk"], market, signal,
                equity=float(state.runtime_config["equity"]),
                risk_cap=float(state.runtime_config["risk_cap"]),
                order_id=str(uuid.uuid5(uuid.NAMESPACE_URL, state.task_id)),
                requested_quantity=state.runtime_config.get("requested_quantity"),
            )
            await self.store.save_capsule(capsule)
            state.risk_artifact_id = risk.artifact_id
            state.constraint_capsule_id = capsule.capsule_id
            state.risk_decision = capsule.decision.value
            event = {
                RiskDecision.APPROVED: "RISK_APPROVED",
                RiskDecision.APPROVED_WITH_CHANGES: "RISK_REVISED",
                RiskDecision.REJECTED: "RISK_REJECTED",
            }[capsule.decision]
            await self.store.append_event(
                state, event, reason_code=capsule.reason_codes[0],
                artifact_ids=[risk.artifact_id], dedupe_key=f"{event}:{risk.artifact_id}",
            )
            return [risk.artifact_id]
        if action == SupervisorAction.APPLY_RISK_REVISION:
            capsule = await self.store.load_capsule(state.constraint_capsule_id)
            signal = await self.artifacts.get_artifact(state.signal_artifact_id)
            risk = await self.artifacts.get_artifact(state.risk_artifact_id)
            market = await self.artifacts.get_artifact(state.market_artifact_id)
            if state.risk_revision_count >= int(state.runtime_config["max_risk_revisions"]):
                raise ProtocolError("RISK_REVISION_LIMIT_REACHED", state.task_id)
            payload = ProposedIntentPayload(
                order_id=capsule.order_id, side=capsule.allowed_side,
                quantity=capsule.approved_quantity, symbol=task.symbol,
                limit_price=(
                    state.runtime_config.get("order_limit_price")
                    or market.payload.price
                ),
                max_slippage_bps=capsule.max_slippage_bps,
                source_signal_artifact=signal.artifact_id,
                source_risk_artifact=risk.artifact_id,
                source_constraint_capsule=capsule.capsule_id,
                expires_at=capsule.expires_at,
            )
            artifact = envelope(
                artifact_type="intent.proposed", task=task,
                producer=agents["supervisor"], payload=payload,
                parents=[signal.artifact_id, risk.artifact_id],
            )
            await self.artifacts.save_artifact(artifact)
            state.proposed_intent_artifact_id = artifact.artifact_id
            state.risk_revision_count += 1
            return [artifact.artifact_id]
        if action == SupervisorAction.REQUEST_APPROVAL:
            proposed = await self.artifacts.get_artifact(
                state.proposed_intent_artifact_id
            )
            signal = await self.artifacts.get_artifact(state.signal_artifact_id)
            risk = await self.artifacts.get_artifact(state.risk_artifact_id)
            capsule = await self.store.load_capsule(state.constraint_capsule_id)
            await self.store.checkpoint(state, "BEFORE_WAITING_APPROVAL")
            digest = self._approval_digest(
                proposed, signal, risk, capsule,
                originating_principal_id=task.originating_principal_id,
                required_approver_id=task.required_approver_id,
            )
            request = ApprovalRequest(
                task_id=state.task_id, trace_id=state.trace_id,
                thread_id=state.thread_id,
                proposed_intent_artifact_id=proposed.artifact_id,
                signal_artifact_id=signal.artifact_id,
                risk_artifact_id=risk.artifact_id,
                constraint_capsule_id=capsule.capsule_id,
                approval_digest=digest, requested_by="supervisor-agent",
                originating_principal_id=task.originating_principal_id,
                required_approver_id=task.required_approver_id,
                intent_id=proposed.payload.order_id,
                symbol=proposed.payload.symbol, side=proposed.payload.side,
                quantity=str(proposed.payload.quantity),
                limit_price=str(proposed.payload.limit_price),
                agent_id=proposed.producer_agent_id,
                intent_version=proposed.schema_version,
                policy_version=capsule.policy_version,
                constraint_digest=capsule.constraint_digest,
                expires_at=min(state.deadline, capsule.expires_at),
            )
            settings = load_settings()
            if settings.approval_signature_mode == SignatureMode.EIP712_V1.value:
                bound_domain = deployment_domain(
                    settings.signature_project_id,
                    settings.signature_deployment_id,
                    settings.signature_environment,
                )
                binding = await self.store.active_approver_key(
                    approver_id=task.required_approver_id,
                    deployment_domain=bound_domain,
                    environment=settings.signature_environment,
                )
                request = prepare_signed_approval(
                    request,
                    expected_signer_address=binding.signer_address,
                    expected_key_version=binding.key_version,
                    project_id=settings.signature_project_id,
                    deployment_id=settings.signature_deployment_id,
                    environment=settings.signature_environment,
                    chain_id=settings.eip712_chain_id,
                )
            request = await self.store.create_approval(request, state)
            state.approval_request_id = request.approval_request_id
            state.approval_status = request.status.value
            state.runtime_config["approval_digest"] = request.approval_digest
            state.transition(TaskStatus.WAITING_APPROVAL)
            return []
        if action == SupervisorAction.WAIT:
            return []
        if action == SupervisorAction.TERMINATE_NO_ACTION:
            state.transition(TaskStatus.SUCCEEDED_NO_ACTION)
            await self.store.append_event(
                state, "TASK_COMPLETED", reason_code="HOLD_NO_ACTION",
                dedupe_key="TASK_COMPLETED:NO_ACTION",
            )
            return []
        if action == SupervisorAction.TERMINATE_REJECTED:
            state.transition(TaskStatus.REJECTED)
            await self.store.append_event(
                state, "TASK_FAILED", reason_code=state.planner_reason_code,
                dedupe_key="TASK_FAILED:REJECTED",
            )
            return []
        if action == SupervisorAction.TERMINATE_FAILED:
            state.transition(TaskStatus.FAILED)
            return []
        if action == SupervisorAction.GENERATE_PROOF:
            await self._verify_current_approval(state)
            order = await self._generate_proof_order(state)
            await self.store.save_proof_material(state.task_id, order)
            state.proof_receipt_ref = order["proof_receipt"]["proof_digest"]
            await self.store.append_event(
                state, "PROOF_CREATED", reason_code="FIXTURE_PROOF",
                dedupe_key=f"PROOF_CREATED:{state.proof_receipt_ref}",
            )
            return []
        if action == SupervisorAction.SUBMIT_INTENT:
            await self._verify_current_approval(state)
            order = await self.store.load_proof_material(state.task_id)
            proposed = await self.artifacts.get_artifact(
                state.proposed_intent_artifact_id
            )
            risk = await self.artifacts.get_artifact(state.risk_artifact_id)
            intent_artifact = FederatedArtifact(
                artifact_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{state.task_id}:order")),
                artifact_type="order.intent", task_id=state.task_id,
                trace_id=state.trace_id, producer_agent_id="supervisor-agent",
                producer_version="1.0",
                payload=OrderIntentPayload(
                    order_id=order["order_id"], side=order["action"],
                    quantity=order["quantity"], symbol=order["symbol"],
                    execution_constraints={
                        "limit_price": order["entry_price"],
                        "max_slippage_bps": proposed.payload.max_slippage_bps,
                    },
                    source_signal_artifact=state.signal_artifact_id,
                    source_risk_artifact=state.risk_artifact_id,
                    source_constraint_capsule=state.constraint_capsule_id,
                    witness_commitment=order["witness_hash"],
                    proof_receipt_reference=state.proof_receipt_ref,
                ),
                parent_artifact_ids=[
                    state.proposed_intent_artifact_id, state.signal_artifact_id,
                    state.risk_artifact_id,
                ],
                model_version="offline-v1", confidence=risk.confidence,
                expires_at=state.deadline, privacy_label="INTERNAL",
                disclosure_fields=list(OrderIntentPayload.model_fields),
            )
            try:
                await self.artifacts.save_artifact(intent_artifact)
            except Exception:
                existing = await self.artifacts.get_artifact(intent_artifact.artifact_id)
                if existing.payload_digest != intent_artifact.payload_digest:
                    raise ProtocolError("ARTIFACT_CONFLICT", intent_artifact.artifact_id)
            from src.layer2_cow.app import submit_intent
            await submit_intent(self._layer2_intent(order, state))
            state.layer2_intent_id = order["order_id"]
            await self.store.append_event(
                state, "INTENT_SUBMITTED",
                artifact_ids=[intent_artifact.artifact_id],
                dedupe_key=f"INTENT_SUBMITTED:{order['order_id']}",
            )
            if task.coordination_batch_id:
                state.transition(TaskStatus.WAITING_BATCH)
                await self.store.append_event(
                    state, "BATCH_READY", reason_code=task.coordination_batch_id,
                    dedupe_key=f"BATCH_READY:{task.coordination_batch_id}",
                )
            return [intent_artifact.artifact_id]
        if action == SupervisorAction.SETTLE_EXECUTION:
            lifecycle = await lifecycle_by_trace(state.trace_id)
            settlements = lifecycle.get("settlements", [])
            if settlements:
                state.settlement_id = settlements[0]["settlement_id"]
                state.execution_job_ids = [
                    item["execution_job_id"]
                    for item in lifecycle.get("execution_jobs", [])
                ]
            else:
                intents = await load_unsettled_intents()
                selected = [item for item in intents if item.trace_id == state.trace_id]
                if not selected:
                    raise ProtocolError("INTENT_RECOVERY_FAILED", state.task_id)
                result = BatchAuctionEngine().run_batch(Batch(intents=selected))
                jobs = await persist_batch_and_execution_jobs(result, selected)
                state.settlement_id = result.batch_id
                state.execution_job_ids = jobs
                await self.store.append_event(
                    state, "SETTLEMENT_CREATED",
                    dedupe_key=f"SETTLEMENT_CREATED:{result.batch_id}",
                )
                for job_id in jobs:
                    await self.store.append_event(
                        state, "EXECUTION_JOB_CREATED",
                        dedupe_key=f"EXECUTION_JOB_CREATED:{job_id}",
                    )
            if state.runtime_config.get("execute"):
                worker = ExecutionWorker()
                for _ in state.execution_job_ids:
                    await worker.run_once()
                for job_id in state.execution_job_ids:
                    detail = await execution_job_detail(job_id)
                    state.final_receipt_ids.extend(
                        item["receipt_id"] for item in detail.get("receipts", [])
                        if item["receipt_id"] not in state.final_receipt_ids
                    )
            state.transition(TaskStatus.SUCCEEDED)
            await self.store.append_event(
                state, "TASK_COMPLETED", dedupe_key="TASK_COMPLETED:SUCCEEDED"
            )
            return []
        raise ProtocolError("PLANNER_ACTION_DENIED", action.value)

    async def _generate_proof_order(self, state):
        market = await self.artifacts.get_artifact(state.market_artifact_id)
        signal = await self.artifacts.get_artifact(state.signal_artifact_id)
        capsule = await self.store.load_capsule(state.constraint_capsule_id)
        bands = signal.payload.indicator_values
        generated = legacy_orchestrator({
            "signal": signal.payload.signal,
            "risk": {
                "approved": True,
                "proposed_notional": capsule.approved_quantity * (
                    state.runtime_config.get("order_limit_price")
                    or market.payload.price
                ),
                "max_allowed_notional": (
                    float(state.runtime_config["equity"])
                    * float(state.runtime_config["risk_cap"])
                ),
                "position_size": capsule.approved_quantity,
                "stop_loss": market.payload.price * (
                    .98 if signal.payload.signal == "BUY" else 1.02
                ),
                "take_profit": market.payload.price * (
                    1.04 if signal.payload.signal == "BUY" else .96
                ),
                "reason": capsule.reason_codes[0],
            },
            "bands": bands, "current_price": market.payload.price,
            "order_limit_price": state.runtime_config.get("order_limit_price"),
            "prices": market.payload.prices, "bb_window": 20,
            "fetched_at": market.payload.timestamp,
            "symbol": market.payload.symbol, "exchange": "simulation",
            "signal_reason": signal.payload.reason_code,
            "total_equity": state.runtime_config["equity"],
            "risk_cap": state.runtime_config["risk_cap"],
            "protocol_order_id": capsule.order_id,
            "protocol_task_id": state.task_id,
            "protocol_trace_id": state.trace_id,
            "source_artifact_ids": [
                state.market_artifact_id, *state.research_artifact_ids,
                state.signal_artifact_id, state.risk_artifact_id,
                state.proposed_intent_artifact_id,
            ],
        })
        if generated["final_order"] is None:
            raise ProtocolError("PROOF_GENERATION_FAILED", state.task_id)
        return generated["final_order"]

    @staticmethod
    def _layer2_intent(order, state):
        task = DynamicAgentRuntime._task(state)
        return Intent(
            agent_id="supervisor-agent", symbol=order["symbol"],
            side=order["action"], amount=order["quantity"],
            limit_price=order["entry_price"], witness_hash=order["witness_hash"],
            task_id=state.task_id, trace_id=state.trace_id,
            order_id=order["order_id"], nonce=order["nonce"],
            model_version=order["model_version"],
            circuit_version=order["circuit_version"],
            proof_expires_at=order["proof_expires_at"],
            public_inputs=order["public_inputs"],
            proof_receipt=order["proof_receipt"],
            originating_principal_id=task.originating_principal_id,
            approval_request_id=state.approval_request_id,
            approval_digest=state.runtime_config.get("approval_digest"),
            coordination_batch_id=task.coordination_batch_id,
            timestamp=order["timestamp"], schema_version=order["schema_version"],
        )

    async def _validate_resume_inputs(self, state):
        for artifact_id in [
            state.market_artifact_id, *state.research_artifact_ids,
            state.signal_artifact_id, state.risk_artifact_id,
            state.proposed_intent_artifact_id,
        ]:
            if artifact_id:
                artifact = await self.artifacts.get_artifact(artifact_id)
                if not artifact.verify_integrity():
                    raise ProtocolError("ARTIFACT_TAMPERED", artifact_id)
        if state.constraint_capsule_id:
            capsule = await self.store.load_capsule(state.constraint_capsule_id)
            if capsule.expires_at <= utc_now():
                raise ProtocolError("CONSTRAINT_EXPIRED", capsule.capsule_id)

    @staticmethod
    def _approval_digest(
        proposed, signal, risk, capsule, *,
        originating_principal_id="demo-principal",
        required_approver_id="test-operator",
    ):
        return content_digest({
            "task_id": proposed.task_id,
            "proposed_order": proposed.payload.model_dump(mode="json"),
            "signal_digest": signal.payload_digest,
            "risk_digest": risk.payload_digest,
            "constraint_digest": capsule.constraint_digest,
            "side": proposed.payload.side,
            "quantity": proposed.payload.quantity,
            "max_slippage_bps": proposed.payload.max_slippage_bps,
            "expiry": proposed.payload.expires_at.isoformat(),
            "originating_principal_id": originating_principal_id,
            "required_approver_id": required_approver_id,
            "approval_version": 1,
            "schema_version": proposed.schema_version,
        })

    async def _verify_approval_digest(self, state, request):
        proposed = await self.artifacts.get_artifact(
            state.proposed_intent_artifact_id
        )
        signal = await self.artifacts.get_artifact(state.signal_artifact_id)
        risk = await self.artifacts.get_artifact(state.risk_artifact_id)
        capsule = await self.store.load_capsule(state.constraint_capsule_id)
        task = self._task(state)
        if request.binding_schema_version == "1.0":
            expected = content_digest({
                "task_id": proposed.task_id,
                "proposed_order": proposed.payload.model_dump(
                    mode="json", exclude={"limit_price"}
                ),
                "signal_digest": signal.payload_digest,
                "risk_digest": risk.payload_digest,
                "constraint_digest": capsule.constraint_digest,
                "side": proposed.payload.side,
                "quantity": proposed.payload.quantity,
                "max_slippage_bps": proposed.payload.max_slippage_bps,
                "expiry": proposed.payload.expires_at.isoformat(),
                "schema_version": proposed.schema_version,
            })
            if request.approval_digest != expected:
                raise ProtocolError(
                    "APPROVAL_DIGEST_MISMATCH", request.approval_request_id
                )
            return
        expected = self._approval_digest(
            proposed, signal, risk, capsule,
            originating_principal_id=task.originating_principal_id,
            required_approver_id=task.required_approver_id,
        )
        if request.approval_digest != expected:
            raise ProtocolError("APPROVAL_DIGEST_MISMATCH", request.approval_request_id)
        bindings = {
            "originating_principal_id": task.originating_principal_id,
            "required_approver_id": task.required_approver_id,
            "intent_id": proposed.payload.order_id,
            "symbol": proposed.payload.symbol,
            "side": proposed.payload.side,
            "quantity": str(proposed.payload.quantity),
            "limit_price": str(proposed.payload.limit_price),
        }
        for field, expected_value in bindings.items():
            if str(getattr(request, field)) != expected_value:
                raise ProtocolError(
                    "APPROVAL_BINDING_MISMATCH",
                    f"approval field {field} no longer matches the approved intent",
                )

    async def _verify_current_approval(self, state):
        request = await self.store.get_approval(state.task_id)
        if request.status != ApprovalStatus.APPROVED:
            raise ProtocolError("APPROVAL_REQUIRED", request.status.value)
        if request.expires_at <= utc_now():
            raise ProtocolError("APPROVAL_EXPIRED", request.approval_request_id)
        await self._verify_approval_digest(state, request)
        if request.signature_mode == SignatureMode.EIP712_V1:
            await self.store.verify_signed_approval_evidence(
                request.approval_request_id
            )

    @staticmethod
    def _journal_inputs(state, action):
        return {
            "action": action.value,
            "market": state.market_artifact_id,
            "research": state.research_artifact_ids,
            "signal": state.signal_artifact_id,
            "risk": state.risk_artifact_id,
            "constraint": state.constraint_capsule_id,
            "proposed": state.proposed_intent_artifact_id,
            "approval": state.approval_request_id,
            "approval_status": state.approval_status,
            "proof": state.proof_receipt_ref,
            "intent": state.layer2_intent_id,
            "settlement": state.settlement_id,
        }

    @staticmethod
    def _task(state):
        fields = TaskSpec.model_fields
        return TaskSpec.model_validate({
            key: value for key, value in state.task_spec_snapshot.items()
            if key in fields
        })
