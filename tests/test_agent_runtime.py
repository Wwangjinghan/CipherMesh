from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest
import httpx
from pydantic import ValidationError
from sqlalchemy import select, update

from src.agent_protocol.common import content_digest, utc_now
from src.agent_protocol.errors import ProtocolError
from src.agent_protocol.store import FederatedArtifactRow
from src.agent_runtime.models import (
    ApprovalDecision, ApprovalRequest, ApprovalStatus, OperatorAuthorizer,
)
from src.agent_runtime.planner import (
    SupervisorAction, SupervisorStateSummary, ValidatedLLMPlanner,
)
from src.agent_runtime.runtime import DynamicAgentRuntime
from src.agent_runtime.state import (
    CipherMeshState, TaskStatus, validate_transition,
)
from src.agent_runtime.store import (
    AgentEventRow, AgentTaskRow, ApprovalRequestRow, LangGraphCheckpointRow,
    NodeJournalRow, RuntimeCheckpointRow, RuntimeStore, ConstraintCapsuleRow,
)
from src.layer2_cow.db import close_db, get_session, init_db


@pytest.fixture(autouse=True)
def runtime_env(monkeypatch, tmp_path):
    asyncio.run(close_db())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APPROVAL_TEST_OPERATORS", "test-operator,other-operator")
    monkeypatch.setenv("PROOF_PROVIDER", "fixture")
    monkeypatch.setenv("EXECUTION_ROUTER", "mock")
    monkeypatch.setenv("SIMULATED_FUNDS_ONLY", "true")
    monkeypatch.setenv("ENABLE_NOISE_ORDERS", "false")
    monkeypatch.setenv("RESEARCH_MODE", "offline")
    monkeypatch.setenv(
        "LEDGER_DB_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'runtime.db').as_posix()}",
    )
    asyncio.run(init_db())
    yield
    asyncio.run(close_db())


def run(value):
    return asyncio.run(value)


def approval_decision(request, status=ApprovalStatus.APPROVED, operator="test-operator"):
    return ApprovalDecision(
        approval_request_id=request.approval_request_id,
        expected_version=request.version,
        decision=status,
        operator_id=operator,
    )


class MutableClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


def test_state_round_trip_and_sensitive_runtime_objects_are_absent():
    state = CipherMeshState(
        task_id="t", trace_id="x", thread_id="t",
        task_spec_snapshot={"max_steps": 1, "tool_budget": 1, "token_budget": 0},
        deadline=utc_now() + timedelta(minutes=1),
    )
    restored = CipherMeshState.model_validate_json(state.model_dump_json())
    assert restored == state
    forbidden = {"session", "llm_client", "router", "api_key", "witness", "proof"}
    assert not forbidden.intersection(CipherMeshState.model_fields)


def test_incompatible_state_version_fails_closed():
    with pytest.raises(ProtocolError) as raised:
        CipherMeshState(
            state_schema_version="99", task_id="t", trace_id="x", thread_id="t",
            task_spec_snapshot={}, deadline=utc_now() + timedelta(minutes=1),
        )
    assert raised.value.code == "CHECKPOINT_INCOMPATIBLE"


@pytest.mark.parametrize("current,target", [
    (TaskStatus.WAITING_APPROVAL, TaskStatus.SUCCEEDED),
    (TaskStatus.REJECTED, TaskStatus.APPROVED),
    (TaskStatus.SUCCEEDED, TaskStatus.RUNNING),
    (TaskStatus.EXPIRED, TaskStatus.RUNNING),
])
def test_illegal_state_transitions_are_rejected(current, target):
    with pytest.raises(ProtocolError) as raised:
        validate_transition(current, target)
    assert raised.value.code in {"INVALID_STATE_TRANSITION", "TASK_ALREADY_TERMINAL"}


def test_hold_is_no_action_with_no_approval_or_trade_side_effects():
    async def scenario():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="NATURAL")
        assert state.current_status == TaskStatus.SUCCEEDED_NO_ACTION
        assert state.approval_request_id is None
        assert state.proof_receipt_ref is None
        assert state.layer2_intent_id is None
        assert not state.execution_job_ids
    run(scenario())


@pytest.mark.parametrize("scenario", ["BUY", "SELL"])
def test_buy_sell_pause_at_persisted_approval(scenario):
    async def check():
        state = await DynamicAgentRuntime().create_task(scenario=scenario)
        assert state.current_status == TaskStatus.WAITING_APPROVAL
        assert state.proposed_intent_artifact_id
        assert state.approval_request_id
        assert state.proof_receipt_ref is None
        assert state.layer2_intent_id is None
    run(check())


def test_risk_rejection_has_no_approval_or_trade_side_effects():
    async def check():
        state = await DynamicAgentRuntime().create_task(scenario="BUY", equity=0)
        assert state.current_status == TaskStatus.REJECTED
        assert state.approval_request_id is None
        assert state.proof_receipt_ref is None
        assert state.layer2_intent_id is None
    run(check())


def test_step_budget_and_expired_task_fail_safely():
    async def check():
        limited = await DynamicAgentRuntime().create_task(scenario="BUY", max_steps=1)
        assert limited.current_status == TaskStatus.STEP_LIMIT_REACHED
        expired = CipherMeshState(
            task_id="expired", trace_id="expired-trace", thread_id="expired",
            task_spec_snapshot={"max_steps": 1, "tool_budget": 1, "token_budget": 0},
            current_status=TaskStatus.RUNNING,
            deadline=utc_now() - timedelta(seconds=1),
        )
        with pytest.raises(ProtocolError) as raised:
            expired.assert_resumable()
        assert raised.value.code == "TASK_EXPIRED"
    run(check())


def test_research_retry_fail_and_configured_pure_quant_fallback():
    async def check():
        failed = await DynamicAgentRuntime().create_task(
            scenario="BUY", force_low_research=True, max_research_retries=1,
            research_failure_policy="FAIL",
        )
        assert failed.current_status == TaskStatus.FAILED
        assert failed.research_retry_count == 1
        fallback = await DynamicAgentRuntime().create_task(
            scenario="BUY", force_low_research=True, max_research_retries=1,
            research_failure_policy="PURE_QUANT",
        )
        assert fallback.current_status == TaskStatus.WAITING_APPROVAL
        assert fallback.planner_reason_code in {
            "HUMAN_APPROVAL_REQUIRED", "RESEARCH_DEGRADED_TO_PURE_QUANT"
        }
    run(check())


@pytest.mark.parametrize("resolution", ["QUANT", "RESEARCH"])
def test_conflict_enters_bounded_replanning_and_reaches_approval(resolution):
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", force_conflict=True,
            conflict_resolution=resolution, max_replans=2,
        )
        assert state.current_status == TaskStatus.WAITING_APPROVAL
        assert state.replan_count == 1
        events = await runtime.store.events(state.task_id)
        assert "CONFLICT_DETECTED" in {event.event_type for event in events}
        assert "REPLAN_REQUESTED" in {event.event_type for event in events} or resolution == "QUANT"
    run(check())


def test_conflict_retry_limit_terminates():
    async def check():
        state = await DynamicAgentRuntime().create_task(
            scenario="BUY", force_conflict=True, persistent_conflict=True,
            max_quant_rechecks=1, max_replans=2,
        )
        assert state.current_status == TaskStatus.FAILED
    run(check())


def test_risk_revision_proposed_intent_uses_only_approved_quantity():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", equity=1_000, risk_cap=.01,
            requested_quantity=100,
        )
        capsule = await runtime.store.load_capsule(state.constraint_capsule_id)
        proposed = await runtime.artifacts.get_artifact(state.proposed_intent_artifact_id)
        assert state.risk_decision == "APPROVED_WITH_CHANGES"
        assert proposed.payload.quantity == capsule.approved_quantity
        assert proposed.payload.quantity < 100
        assert proposed.payload.source_signal_artifact == state.signal_artifact_id
        assert proposed.payload.source_risk_artifact == state.risk_artifact_id
    run(check())


def test_llm_planner_cannot_choose_unknown_or_non_allowlisted_action():
    summary = SupervisorStateSummary(
        status=TaskStatus.RUNNING, has_market=False, research_sufficient=None,
        has_research=False, has_signal=False, signal_decision=None,
        needs_quant_recheck=False, conflict_detected=False, has_risk=False,
        risk_decision=None, has_proposed_intent=False, approval_status=None,
        has_proof=False, has_submitted_intent=False, has_settlement=False,
    )

    class Unknown:
        def generate_structured(self, **_):
            return {"selected_action": "invent.tool", "reason_code": "X",
                    "input_artifact_ids": [], "expected_output_type": None}

    with pytest.raises(ProtocolError) as raised:
        ValidatedLLMPlanner(Unknown()).plan(summary, {SupervisorAction.FETCH_MARKET})
    assert raised.value.code == "PLANNER_OUTPUT_INVALID"

    class Denied:
        def generate_structured(self, **_):
            return {"selected_action": "SUBMIT_INTENT", "reason_code": "X",
                    "input_artifact_ids": [], "expected_output_type": None}

    with pytest.raises(ProtocolError) as raised:
        ValidatedLLMPlanner(Denied()).plan(summary, {SupervisorAction.FETCH_MARKET})
    assert raised.value.code == "PLANNER_ACTION_DENIED"


def test_approval_digest_binds_exact_plan_and_all_security_digests():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        request = await runtime.store.get_approval(state.task_id)
        proposed = await runtime.artifacts.get_artifact(state.proposed_intent_artifact_id)
        signal = await runtime.artifacts.get_artifact(state.signal_artifact_id)
        risk = await runtime.artifacts.get_artifact(state.risk_artifact_id)
        capsule = await runtime.store.load_capsule(state.constraint_capsule_id)
        assert request.approval_digest == runtime._approval_digest(
            proposed, signal, risk, capsule
        )
        changed = proposed.model_copy(deep=True)
        changed.payload.quantity /= 2
        changed.payload_digest = content_digest(changed.payload)
        assert request.approval_digest != runtime._approval_digest(
            changed, signal, risk, capsule
        )
    run(check())


@pytest.mark.parametrize("scenario", ["BUY", "SELL"])
def test_human_approval_continues_complete_proof_layer2_layer3(scenario):
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario=scenario, execute=True)
        request = await runtime.store.get_approval(state.task_id)
        state = await runtime.approve(state.task_id, approval_decision(request))
        assert state.current_status == TaskStatus.SUCCEEDED
        assert state.proof_receipt_ref
        assert state.layer2_intent_id
        assert state.settlement_id
        assert state.execution_job_ids
        assert state.final_receipt_ids
    run(check())


def test_human_rejection_is_permanent_and_side_effect_free():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        request = await runtime.store.get_approval(state.task_id)
        state = await runtime.approve(
            state.task_id, approval_decision(request, ApprovalStatus.REJECTED)
        )
        assert state.current_status == TaskStatus.REJECTED
        assert state.proof_receipt_ref is None
        with pytest.raises(ProtocolError) as raised:
            await runtime.resume(state.task_id)
        assert raised.value.code == "TASK_ALREADY_TERMINAL"
    run(check())


def test_expired_approval_and_unauthorized_operator_fail_closed(monkeypatch):
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        request = await runtime.store.get_approval(state.task_id)
        with pytest.raises(ProtocolError) as raised:
            await runtime.approve(
                state.task_id, approval_decision(request, operator="anonymous")
            )
        assert raised.value.code == "OPERATOR_FORBIDDEN"
        async with get_session() as session:
            async with session.begin():
                await session.execute(update(ApprovalRequestRow).where(
                    ApprovalRequestRow.approval_request_id == request.approval_request_id
                ).values(expires_at=0))
        with pytest.raises(ProtocolError) as raised:
            await runtime.approve(state.task_id, approval_decision(request))
        assert raised.value.code == "APPROVAL_EXPIRED"
        persisted = await runtime.store.load_state(state.task_id)
        assert persisted.current_status == TaskStatus.EXPIRED
        assert persisted.proof_receipt_ref is None
        assert persisted.layer2_intent_id is None
    run(check())


def test_pending_approval_expires_on_read_at_boundary_exactly_once():
    async def check():
        clock = MutableClock(utc_now())
        runtime = DynamicAgentRuntime(clock=clock)
        state = await runtime.create_task(scenario="BUY", execute=False)
        request = await runtime.store.get_approval(state.task_id)

        clock.value = request.expires_at - timedelta(milliseconds=1)
        before = await runtime.store.get_approval(state.task_id)
        assert before.status == ApprovalStatus.PENDING

        clock.value = request.expires_at
        expired = await runtime.store.get_approval(state.task_id)
        repeated = await runtime.store.get_approval(state.task_id)
        assert expired.status == repeated.status == ApprovalStatus.EXPIRED
        assert expired.version == request.version + 1
        assert expired.expires_at.tzinfo is not None
        assert expired.expires_at.isoformat().endswith("+00:00")

        persisted = await runtime.store.load_state(state.task_id)
        assert persisted.current_status == TaskStatus.EXPIRED
        assert persisted.approval_status == ApprovalStatus.EXPIRED.value
        expiry_events = [
            event for event in await runtime.store.events(state.task_id)
            if event.event_type == "APPROVAL_EXPIRED"
        ]
        assert len(expiry_events) == 1
    run(check())


@pytest.mark.parametrize(
    "decision_status",
    [ApprovalStatus.APPROVED, ApprovalStatus.REJECTED],
)
def test_expired_approval_rejects_operator_decisions_with_injected_clock(
    decision_status,
):
    async def check():
        clock = MutableClock(utc_now())
        runtime = DynamicAgentRuntime(clock=clock)
        state = await runtime.create_task(scenario="BUY", execute=False)
        request = await runtime.store.get_approval(state.task_id)
        clock.value = request.expires_at

        with pytest.raises(ProtocolError) as raised:
            await runtime.approve(
                state.task_id,
                approval_decision(request, decision_status),
            )
        assert raised.value.code == "APPROVAL_EXPIRED"
        persisted = await runtime.store.load_state(state.task_id)
        assert persisted.proof_receipt_ref is None
        assert persisted.layer2_intent_id is None
    run(check())


def test_expired_approval_rejects_resume_with_injected_clock():
    async def check():
        clock = MutableClock(utc_now())
        runtime = DynamicAgentRuntime(clock=clock)
        state = await runtime.create_task(scenario="BUY", execute=False)
        request = await runtime.store.get_approval(state.task_id)
        clock.value = request.expires_at

        with pytest.raises(ProtocolError) as raised:
            await runtime.resume(state.task_id)
        assert raised.value.code == "APPROVAL_EXPIRED"
        assert not any(
            event.event_type == "TASK_RESUMED"
            for event in await runtime.store.events(state.task_id)
        )
    run(check())


def test_production_without_operator_configuration_fails_closed(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("APPROVAL_OPERATOR_IDS", raising=False)
    with pytest.raises(ProtocolError) as raised:
        OperatorAuthorizer().authorize("operator")
    assert raised.value.code == "OPERATOR_AUTH_NOT_CONFIGURED"


def test_approval_idempotency_conflict_and_old_version():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY", execute=False)
        request = await runtime.store.get_approval(state.task_id)
        decision = approval_decision(request)
        completed = await runtime.approve(state.task_id, decision)
        repeated = await runtime.approve(state.task_id, decision)
        assert repeated.current_status == completed.current_status
        with pytest.raises(ProtocolError):
            await runtime.approve(
                state.task_id,
                approval_decision(request, ApprovalStatus.REJECTED),
            )
        stale = decision.model_copy(update={"operator_id": "other-operator"})
        with pytest.raises(ProtocolError):
            await runtime.store.resolve_approval(
                state.task_id, stale, runtime.operator_authorizer
            )
    run(check())


def test_concurrent_approve_reject_only_one_decision_wins():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        request = await runtime.store.get_approval(state.task_id)
        results = await asyncio.gather(
            runtime.store.resolve_approval(
                state.task_id, approval_decision(request),
                runtime.operator_authorizer,
            ),
            runtime.store.resolve_approval(
                state.task_id,
                approval_decision(
                    request, ApprovalStatus.REJECTED, "other-operator"
                ),
                runtime.operator_authorizer,
            ),
            return_exceptions=True,
        )
        assert sum(not isinstance(item, Exception) for item in results) == 1
        final = await runtime.store.get_approval(state.task_id)
        assert final.status in {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}
    run(check())


def test_changed_plan_supersedes_pending_approval():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        old = await runtime.store.get_approval(state.task_id)
        replacement = old.model_copy(update={
            "approval_request_id": "replacement", "approval_digest": "different",
            "version": 1, "status": ApprovalStatus.PENDING,
        })
        await runtime.store.create_approval(replacement, state)
        async with get_session() as session:
            prior = await session.get(ApprovalRequestRow, old.approval_request_id)
        assert prior.status == ApprovalStatus.SUPERSEDED.value
    run(check())


@pytest.mark.parametrize("pause_after", ["RUN_RESEARCH", "RUN_QUANT", "RUN_RISK"])
def test_restart_reuses_completed_artifacts_after_agent_nodes(pause_after):
    async def check():
        runtime = DynamicAgentRuntime()
        paused = await runtime.create_task(
            scenario="BUY", pause_after=pause_after
        )
        before = (
            list(paused.research_artifact_ids), paused.signal_artifact_id,
            paused.risk_artifact_id,
        )
        await close_db()
        await init_db()
        resumed = await DynamicAgentRuntime().resume(paused.task_id)
        after = (
            list(resumed.research_artifact_ids), resumed.signal_artifact_id,
            resumed.risk_artifact_id,
        )
        assert resumed.current_status == TaskStatus.WAITING_APPROVAL
        for old, new in zip(before, after):
            if old:
                assert old == new
    run(check())


def test_restart_while_waiting_stays_waiting_and_cannot_bypass_approval():
    async def check():
        runtime = DynamicAgentRuntime()
        waiting = await runtime.create_task(scenario="BUY")
        await close_db()
        await init_db()
        resumed = await DynamicAgentRuntime().resume(waiting.task_id)
        assert resumed.current_status == TaskStatus.WAITING_APPROVAL
        assert resumed.proof_receipt_ref is None
        assert resumed.layer2_intent_id is None
    run(check())


@pytest.mark.parametrize("pause_after", ["GENERATE_PROOF", "SUBMIT_INTENT"])
def test_post_approval_restart_does_not_duplicate_proof_or_intent(pause_after):
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY", pause_after=pause_after)
        request = await runtime.store.get_approval(state.task_id)
        paused = await runtime.approve(state.task_id, approval_decision(request))
        proof = paused.proof_receipt_ref
        order_id = paused.layer2_intent_id
        await close_db()
        await init_db()
        completed = await DynamicAgentRuntime().resume(paused.task_id)
        assert completed.current_status == TaskStatus.SUCCEEDED
        if proof:
            assert completed.proof_receipt_ref == proof
        if order_id:
            assert completed.layer2_intent_id == order_id
        events = await RuntimeStore().events(paused.task_id)
        names = [event.event_type for event in events]
        assert names.count("PROOF_CREATED") == 1
        assert names.count("INTENT_SUBMITTED") == 1
    run(check())


def test_terminal_resume_has_no_duplicate_execution_side_effects():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        request = await runtime.store.get_approval(state.task_id)
        done = await runtime.approve(state.task_id, approval_decision(request))
        jobs = list(done.execution_job_ids)
        with pytest.raises(ProtocolError):
            await runtime.resume(done.task_id)
        unchanged = await runtime.store.load_state(done.task_id)
        assert unchanged.execution_job_ids == jobs
    run(check())


def test_checkpoint_and_journal_are_persistent_and_queryable():
    async def check():
        state = await DynamicAgentRuntime().create_task(
            scenario="BUY", pause_after="RUN_QUANT"
        )
        async with get_session() as session:
            checkpoints = (await session.execute(select(LangGraphCheckpointRow).where(
                LangGraphCheckpointRow.thread_id == state.thread_id
            ))).scalars().all()
            journals = (await session.execute(select(NodeJournalRow).where(
                NodeJournalRow.task_id == state.task_id
            ))).scalars().all()
        assert checkpoints
        assert {row.node_name for row in journals} >= {
            "FETCH_MARKET", "RUN_RESEARCH", "RUN_QUANT"
        }
        assert all(row.status == "COMPLETED" for row in journals)
    run(check())


def test_tampered_artifact_blocks_resume():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", pause_after="RUN_QUANT"
        )
        async with get_session() as session:
            async with session.begin():
                row = await session.get(FederatedArtifactRow, state.signal_artifact_id)
                raw = json.loads(row.artifact_json)
                raw["payload"]["confidence"] = 0.123
                row.artifact_json = json.dumps(raw)
        with pytest.raises((ProtocolError, ValidationError)):
            await runtime.resume(state.task_id)
    run(check())


def test_expired_capsule_on_resume_enters_expired_terminal_state():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", pause_after="RUN_RISK"
        )
        capsule = await runtime.store.load_capsule(state.constraint_capsule_id)
        capsule.expires_at = utc_now() - timedelta(seconds=1)
        capsule.constraint_digest = ""
        capsule = type(capsule).model_validate(capsule.model_dump())
        async with get_session() as session:
            async with session.begin():
                row = await session.get(
                    ConstraintCapsuleRow, state.constraint_capsule_id
                )
                row.capsule_json = capsule.model_dump_json()
                row.constraint_digest = capsule.constraint_digest
                row.expires_at = 0
        resumed = await runtime.resume(state.task_id)
        assert resumed.current_status == TaskStatus.EXPIRED
        assert resumed.proof_receipt_ref is None
        assert resumed.layer2_intent_id is None
    run(check())


def test_checkpoint_write_failure_stops_before_next_side_effect(monkeypatch):
    async def check():
        runtime = DynamicAgentRuntime()
        original = runtime.store.checkpoint

        async def fail_after_research(state, node_name):
            if node_name == "RUN_RESEARCH":
                raise ProtocolError("CHECKPOINT_WRITE_FAILED", node_name)
            return await original(state, node_name)

        monkeypatch.setattr(runtime.store, "checkpoint", fail_after_research)
        with pytest.raises(ProtocolError) as raised:
            await runtime.create_task(scenario="BUY")
        assert raised.value.code == "CHECKPOINT_WRITE_FAILED"
        async with get_session() as session:
            artifact_types = set((await session.execute(
                select(FederatedArtifactRow.artifact_type)
            )).scalars().all())
        assert "research.report" in artifact_types
        assert "quant.signal" not in artifact_types
        assert "order.intent" not in artifact_types
    run(check())


def test_budget_counters_persist_and_atomic_competition_does_not_overdraw():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", pause_after="FETCH_MARKET", max_steps=3,
            tool_budget=2,
        )
        store = runtime.store
        results = await asyncio.gather(
            store.reserve_budget(state.task_id, tools=1),
            store.reserve_budget(state.task_id, tools=1),
            return_exceptions=True,
        )
        assert sum(item is None for item in results) == 1
        async with get_session() as session:
            row = await session.get(AgentTaskRow, state.task_id)
        assert row.used_steps == 1
        assert row.used_tool_calls == 2
    run(check())


def test_token_budget_and_retry_step_usage_are_persistent():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(
            scenario="BUY", pause_after="FETCH_MARKET",
            token_budget=5, max_steps=10,
        )
        await runtime.store.reserve_budget(state.task_id, tokens=5)
        with pytest.raises(ProtocolError) as raised:
            await runtime.store.reserve_budget(state.task_id, tokens=1)
        assert raised.value.code == "BUDGET_EXHAUSTED"
        async with get_session() as session:
            row = await session.get(AgentTaskRow, state.task_id)
        assert row.used_tokens == 5

        retried = await DynamicAgentRuntime().create_task(
            scenario="BUY", force_low_research=True,
            max_research_retries=1, research_failure_policy="FAIL",
        )
        assert retried.research_retry_count == 1
        assert retried.step_count >= 3
    run(check())


def test_event_sequence_is_stable_deduplicated_and_contains_no_sensitive_text():
    async def check():
        runtime = DynamicAgentRuntime()
        state = await runtime.create_task(scenario="BUY")
        events = await runtime.store.events(state.task_id)
        assert [event.sequence for event in events] == list(range(1, len(events) + 1))
        rendered = " ".join(event.model_dump_json() for event in events)
        assert "api_key" not in rendered.casefold()
        assert "chain_of_thought" not in rendered.casefold()
        assert "witness" not in rendered.casefold()
        before = len(events)
        await runtime.store.append_event(
            state, "APPROVAL_REQUESTED", dedupe_key=f"APPROVAL_REQUESTED:{state.approval_request_id}"
        )
        assert len(await runtime.store.events(state.task_id)) == before
    run(check())


def test_offline_runtime_does_not_access_external_llm_rpc_or_router(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "must-not-be-used")

    async def check():
        state = await DynamicAgentRuntime().create_task(scenario="NATURAL")
        assert state.current_status == TaskStatus.SUCCEEDED_NO_ACTION
        events = await RuntimeStore().events(state.task_id)
        assert "must-not-be-used" not in "".join(e.model_dump_json() for e in events)
    run(check())


def test_agent_task_api_exposes_state_events_approval_and_cancel():
    async def check():
        from src.layer2_cow.app import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await client.post(
                "/agent/tasks", json={
                    "scenario": "BUY", "execute": False,
                    "max_steps": 32, "tool_budget": 20,
                },
            )
            assert created.status_code == 200
            state = created.json()
            task_id = state["task_id"]
            assert state["current_status"] == "WAITING_APPROVAL"

            fetched = await client.get(f"/agent/tasks/{task_id}")
            events = await client.get(f"/agent/tasks/{task_id}/events")
            approval = await client.get(f"/agent/tasks/{task_id}/approval")
            assert fetched.status_code == events.status_code == approval.status_code == 200
            assert events.json()[0]["event_type"] == "TASK_CREATED"

            cancelled = await client.post(f"/agent/tasks/{task_id}/cancel")
            assert cancelled.status_code == 200
            assert cancelled.json()["current_status"] == "CANCELLED"
            resumed = await client.post(f"/agent/tasks/{task_id}/resume")
            assert resumed.status_code == 409
    run(check())


def test_expired_approval_is_rejected_by_direct_api_requests():
    async def check():
        from src.layer2_cow.app import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await client.post(
                "/agent/tasks",
                json={
                    "scenario": "BUY",
                    "execute": False,
                    "max_steps": 32,
                    "tool_budget": 20,
                },
            )
            task_id = created.json()["task_id"]
            approval = (
                await client.get(f"/agent/tasks/{task_id}/approval")
            ).json()
            async with get_session() as session:
                async with session.begin():
                    await session.execute(
                        update(ApprovalRequestRow)
                        .where(
                            ApprovalRequestRow.approval_request_id
                            == approval["approval_request_id"]
                        )
                        .values(expires_at=0)
                    )

            authoritative = await client.get(
                f"/agent/tasks/{task_id}/approval"
            )
            assert authoritative.status_code == 200
            assert authoritative.json()["status"] == "EXPIRED"
            for decision in ("APPROVED", "REJECTED"):
                response = await client.post(
                    f"/agent/tasks/{task_id}/approval",
                    json={
                        "approval_request_id": approval["approval_request_id"],
                        "expected_version": authoritative.json()["version"],
                        "decision": decision,
                        "reason_code": "EXPIRED_API_TEST",
                    },
                )
                assert response.status_code == 409
                assert response.json()["error_code"] == "APPROVAL_EXPIRED"
            resumed = await client.post(f"/agent/tasks/{task_id}/resume")
            assert resumed.status_code == 409
            assert resumed.json()["error_code"] == "APPROVAL_EXPIRED"
    run(check())
