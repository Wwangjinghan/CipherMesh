from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel

from src.agent_protocol.errors import ProtocolError

from .state import CipherMeshState, SupervisorAction, TaskStatus


class SupervisorStateSummary(BaseModel):
    status: TaskStatus
    has_market: bool
    research_sufficient: bool | None
    has_research: bool
    has_signal: bool
    signal_decision: str | None
    needs_quant_recheck: bool
    conflict_detected: bool
    has_risk: bool
    risk_decision: str | None
    has_proposed_intent: bool
    approval_status: str | None
    has_proof: bool
    has_submitted_intent: bool
    has_settlement: bool

    @classmethod
    def from_state(cls, state: CipherMeshState) -> "SupervisorStateSummary":
        return cls(
            status=state.current_status,
            has_market=state.market_artifact_id is not None,
            research_sufficient=state.research_sufficient,
            has_research=bool(state.research_artifact_ids),
            has_signal=state.signal_artifact_id is not None,
            signal_decision=state.signal_decision,
            needs_quant_recheck=state.needs_quant_recheck,
            conflict_detected=state.conflict_detected,
            has_risk=state.risk_artifact_id is not None,
            risk_decision=state.risk_decision,
            has_proposed_intent=state.proposed_intent_artifact_id is not None,
            approval_status=state.approval_status,
            has_proof=state.proof_receipt_ref is not None,
            has_submitted_intent=state.layer2_intent_id is not None,
            has_settlement=state.settlement_id is not None,
        )


class SupervisorDecision(BaseModel):
    selected_action: SupervisorAction
    reason_code: str
    input_artifact_ids: list[str]
    expected_output_type: str | None
    retryable: bool = False
    decision_version: str = "1.0"


class SupervisorPlanner(Protocol):
    def plan(
        self,
        state_summary: SupervisorStateSummary,
        allowed_actions: set[SupervisorAction],
    ) -> SupervisorDecision: ...


class DeterministicSupervisorPlanner:
    """Bounded offline planner. It can only select a supplied enum member."""

    def plan(self, state_summary, allowed_actions):
        candidates: list[tuple[SupervisorAction, str, str | None, bool]] = []
        s = state_summary
        if not s.has_market:
            candidates.append((SupervisorAction.FETCH_MARKET, "MARKET_REQUIRED", "market.snapshot", False))
        elif not s.has_research:
            candidates.append((SupervisorAction.RUN_RESEARCH, "RESEARCH_REQUIRED", "research.report", True))
        elif s.research_sufficient is False:
            candidates.append((SupervisorAction.RETRY_RESEARCH, "RESEARCH_INSUFFICIENT", "research.report", True))
        elif not s.has_signal:
            candidates.append((
                SupervisorAction.RECHECK_QUANT
                if s.needs_quant_recheck
                else SupervisorAction.RUN_QUANT,
                "QUANT_RECHECK_REQUIRED"
                if s.needs_quant_recheck
                else "SIGNAL_REQUIRED",
                "quant.signal", False,
            ))
        elif s.signal_decision == "HOLD":
            candidates.append((SupervisorAction.TERMINATE_NO_ACTION, "HOLD_NO_ACTION", None, False))
        elif s.conflict_detected:
            candidates.append((SupervisorAction.RESOLVE_CONFLICT, "RESEARCH_QUANT_CONFLICT", None, True))
        elif not s.has_risk:
            candidates.append((SupervisorAction.RUN_RISK, "RISK_REQUIRED", "risk.decision", False))
        elif s.risk_decision == "REJECTED":
            candidates.append((SupervisorAction.TERMINATE_REJECTED, "RISK_REJECTED", None, False))
        elif s.risk_decision == "APPROVED_WITH_CHANGES" and not s.has_proposed_intent:
            candidates.append((SupervisorAction.APPLY_RISK_REVISION, "RISK_REVISION_REQUIRED", "intent.proposed", False))
        elif not s.has_proposed_intent:
            candidates.append((SupervisorAction.APPLY_RISK_REVISION, "PROPOSE_INTENT", "intent.proposed", False))
        elif s.approval_status in {None, "PENDING"}:
            candidates.append((
                SupervisorAction.REQUEST_APPROVAL
                if s.approval_status is None else SupervisorAction.WAIT,
                "HUMAN_APPROVAL_REQUIRED", None, False,
            ))
        elif s.approval_status == "REJECTED":
            candidates.append((SupervisorAction.TERMINATE_REJECTED, "HUMAN_REJECTED", None, False))
        elif s.approval_status == "APPROVED" and not s.has_proof:
            candidates.append((SupervisorAction.GENERATE_PROOF, "APPROVAL_VERIFIED", "proof.receipt", False))
        elif not s.has_submitted_intent:
            candidates.append((SupervisorAction.SUBMIT_INTENT, "PROOF_READY", "layer2.intent", False))
        elif not s.has_settlement:
            candidates.append((SupervisorAction.SETTLE_EXECUTION, "INTENT_SUBMITTED", "execution.receipt", False))
        else:
            candidates.append((SupervisorAction.SETTLE_EXECUTION, "EXECUTION_PENDING", "execution.receipt", False))
        selected, reason, expected, retryable = candidates[0]
        if selected not in allowed_actions:
            raise ProtocolError("PLANNER_ACTION_DENIED", selected.value)
        return SupervisorDecision(
            selected_action=selected,
            reason_code=reason,
            input_artifact_ids=[],
            expected_output_type=expected,
            retryable=retryable,
        )


class ValidatedLLMPlanner:
    """Adapter boundary: validate a provider decision against the graph allowlist."""

    def __init__(self, provider) -> None:
        self.provider = provider

    def plan(self, state_summary, allowed_actions):
        try:
            raw = self.provider.generate_structured(
                state_summary=state_summary.model_dump(mode="json"),
                allowed_actions=sorted(a.value for a in allowed_actions),
                output_schema=SupervisorDecision,
            )
            decision = (
                raw if isinstance(raw, SupervisorDecision)
                else SupervisorDecision.model_validate(raw)
            )
        except Exception as exc:
            raise ProtocolError("PLANNER_OUTPUT_INVALID", type(exc).__name__) from exc
        if decision.selected_action not in allowed_actions:
            raise ProtocolError(
                "PLANNER_ACTION_DENIED", decision.selected_action.value
            )
        return decision
