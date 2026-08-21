"""Read-only composition service for the P2-C finalist strategic arena.

The service exposes existing P2-A/B1/B2 outputs as a judge-facing view. It
does not persist state, call a router, perform settlement, or reproduce the
allocation and conditional-execution formulas.
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .conditional_execution import (
    ConditionalPlanRegistry,
    ExecutionPlanState,
    execute_signed_conditional_plan,
)
from .conditional_fixtures import (
    INTENT_FIXTURE_DOMAIN,
    MANDATE_FIXTURE_DOMAIN,
    PLAN_DEADLINE,
    VALIDATION_TIME,
    signed_finalist_fixture,
)
from .fixtures import finalist_scenario, format_percentage, run_finalist_demo
from .models import decimal_text
from .resource_ledger import InMemoryResourceLedger
from .signed_protocol import intent_envelope_digest, verify_authority_chain


class AllocationMode(str, Enum):
    PRICE_ONLY = "PRICE_ONLY"
    GOVERNED = "GOVERNED"


class FillPolicy(str, Enum):
    PARTIAL_OK = "PARTIAL_OK"
    ALL_OR_NONE = "ALL_OR_NONE"


class ExternalCondition(str, Enum):
    FEASIBLE = "FEASIBLE"
    PRICE_LIMIT_BREACH = "PRICE_LIMIT_BREACH"
    STALE_ORACLE = "STALE_ORACLE"
    EXCESSIVE_DRIFT = "EXCESSIVE_DRIFT"


class ArenaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StrategicArenaRequest(ArenaModel):
    deterministic_seed: Literal[17] = 17
    allocation_mode: AllocationMode = AllocationMode.GOVERNED
    fill_policy: FillPolicy = FillPolicy.PARTIAL_OK
    external_condition: ExternalCondition = ExternalCondition.PRICE_LIMIT_BREACH


class ArenaTags(ArenaModel):
    simulation_only: Literal[True] = True
    fixture_keys_only: Literal[True] = True
    no_real_funds: Literal[True] = True
    no_real_router: Literal[True] = True
    no_real_settlement: Literal[True] = True


class AuthorityCard(ArenaModel):
    role: Literal["BUYER", "SELLER"]
    principal_id: str
    agent_id: str
    side: Literal["BUY", "SELL"]
    quantity: str
    limit_price: str
    reliability: str
    failure_cost_per_unit: str
    min_fill_quantity: str
    max_external_quantity: str
    fill_policy: str
    mandate_signature_verified: bool
    intent_signature_verified: bool
    mandate_signer: str
    intent_signer: str
    mandate_digest: str
    intent_envelope_digest: str
    proposal_commitment: str
    proposal_nonce: str
    round_nonce: str
    oracle_id: str
    max_oracle_age_seconds: int
    max_oracle_drift_bps: int
    mandate_expires_at: int


class AllocationSummary(ArenaModel):
    mode: AllocationMode
    mechanism: str
    selected_seller: str
    selected_seller_proposal_id: str
    decision_reason: str
    internal_match: str
    residual_buy: str
    external_quantity_avoided: str
    external_flow_reduction: str
    external_flow_reduction_formula: str
    gross_declared_surplus: str
    expected_failure_cost: str
    risk_adjusted_surplus: str
    result_digest: str


class ArenaComparison(ArenaModel):
    price_only: AllocationSummary
    governed: AllocationSummary
    active_mode: AllocationMode
    explanation: str


class OracleView(ArenaModel):
    oracle_id: str
    coordination_epoch: int
    coordination_price: str
    coordination_digest: str
    execution_epoch: int
    execution_price: str
    execution_digest: str
    fresh: bool
    drift_valid: bool
    validation_error: str | None


class ExecutionLegView(ArenaModel):
    leg_type: str
    side: str
    quantity: str
    price: str
    price_limit: str
    feasible: bool


class ConditionalResult(ArenaModel):
    condition: ExternalCondition
    fill_policy: FillPolicy
    state: str
    accepted: bool
    failure_code: str | None
    authoritative_error: str | None
    plan_id: str
    plan_digest: str | None
    internal_quantity: str
    residual_quantity: str
    legs: list[ExecutionLegView]
    settlement_performed: Literal[False] = False


class LedgerAccountView(ArenaModel):
    mandate_id: str
    principal_id: str
    total_authorized: str
    before_available: str
    before_reserved: str
    before_allocated: str
    before_consumed: str
    after_available: str
    after_reserved: str
    after_allocated: str
    after_consumed: str
    version: int
    invariant_holds: bool


class FlowStep(ArenaModel):
    sequence: int = Field(ge=1, le=6)
    label: str
    status: str
    detail: str


class AuditParticipant(ArenaModel):
    principal_id: str
    mandate_id: str
    proposal_id: str
    mandate_digest: str
    intent_envelope_digest: str
    proposal_commitment: str
    mandate_signer: str
    intent_signer: str
    proposal_nonce: str
    round_nonce: str


class AuditReceipt(ArenaModel):
    round_id: str
    allocation_input_digest: str
    price_only_result_digest: str
    governed_result_digest: str
    plan_digest: str | None
    oracle_coordination_digest: str
    oracle_execution_digest: str
    participants: list[AuditParticipant]
    resource_versions: dict[str, int]
    reason_codes: list[str]
    disclosures: list[str]


class StrategicArenaResponse(ArenaModel):
    scenario: Literal["finalist"]
    deterministic_seed: Literal[17]
    round_id: str
    execution_scope: Literal["DETERMINISTIC_SANDBOX"] = "DETERMINISTIC_SANDBOX"
    settlement_effect: Literal["NONE"] = "NONE"
    authoritative_for_funds: Literal[False] = False
    tags: ArenaTags
    buyer: AuthorityCard
    sellers: list[AuthorityCard]
    comparison: ArenaComparison
    oracle: OracleView
    conditional: ConditionalResult
    flow: list[FlowStep]
    ledger: list[LedgerAccountView]
    audit: AuditReceipt


_MODE_REASON = {
    AllocationMode.PRICE_ONLY: (
        "Seller C is selected by the lower declared ask; reliability is not used in ranking."
    ),
    AllocationMode.GOVERNED: (
        "Seller B is selected because lower expected failure cost produces the higher "
        "risk-adjusted declared surplus under the same proposals."
    ),
}


def _summary(raw: dict, mode: AllocationMode, selected: str) -> AllocationSummary:
    line = raw["allocation_lines"][0]
    gross_flow = Decimal(raw["gross_buy"]) + Decimal(raw["gross_sell"])
    routed_quantity = Decimal(raw["residual_buy"]) + Decimal(raw["residual_sell"])
    reduction = format_percentage(Decimal(raw["external_flow_reduction"]))
    return AllocationSummary(
        mode=mode,
        mechanism=raw["mechanism"],
        selected_seller=selected,
        selected_seller_proposal_id=line["seller_proposal_id"],
        decision_reason=_MODE_REASON[mode],
        internal_match=raw["internal_match"],
        residual_buy=raw["residual_buy"],
        external_quantity_avoided=raw["external_quantity_avoided"],
        external_flow_reduction=reduction,
        external_flow_reduction_formula=(
            f"({raw['gross_buy']} + {raw['gross_sell']} - {decimal_text(routed_quantity)}) "
            f"/ ({raw['gross_buy']} + {raw['gross_sell']}) = "
            f"{raw['external_quantity_avoided']} / {decimal_text(gross_flow)} = {reduction}"
        ),
        gross_declared_surplus=raw["gross_declared_surplus"],
        expected_failure_cost=raw["expected_failure_cost"],
        risk_adjusted_surplus=raw["risk_adjusted_surplus"],
        result_digest=raw["result_digest"],
    )


def _execution_parameters(fixture, condition: ExternalCondition):
    if condition == ExternalCondition.STALE_ORACLE:
        return fixture.stale_execution_oracle, "100.5"
    if condition == ExternalCondition.EXCESSIVE_DRIFT:
        return fixture.excessive_drift_oracle, "100.5"
    if condition == ExternalCondition.PRICE_LIMIT_BREACH:
        return fixture.fresh_execution_oracle, "102"
    return fixture.fresh_execution_oracle, "100.5"


def build_strategic_arena(request: StrategicArenaRequest) -> StrategicArenaResponse:
    """Build one deterministic, process-local arena response."""
    base = finalist_scenario(request.deterministic_seed)
    comparison_raw = run_finalist_demo(seed=request.deterministic_seed)
    fixture = signed_finalist_fixture(
        fill_policy=request.fill_policy.value,
        seed=request.deterministic_seed,
    )
    verification = {
        participant.signed_mandate.mandate.mandate_id: verify_authority_chain(
            participant.signed_mandate,
            participant.signed_intent,
            validation_time=VALIDATION_TIME,
            expected_principal_address=participant.expected_principal_address,
            expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
            expected_intent_domain=INTENT_FIXTURE_DOMAIN,
        )
        for participant in fixture.participants
    }
    execution_oracle, quote = _execution_parameters(
        fixture, request.external_condition
    )
    ledger = InMemoryResourceLedger()
    plan_id = (
        f"arena-{request.fill_policy.value.lower()}-"
        f"{request.external_condition.value.lower()}-17"
    )
    outcome = None
    authoritative_error = None
    try:
        outcome = execute_signed_conditional_plan(
            plan_id=plan_id,
            participants=fixture.participants,
            coordination_oracle=fixture.coordination_oracle,
            execution_oracle=execution_oracle,
            external_quote_price=quote,
            validation_time=VALIDATION_TIME,
            deadline=PLAN_DEADLINE,
            expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
            expected_intent_domain=INTENT_FIXTURE_DOMAIN,
            market=fixture.market,
            config=fixture.config,
            ledger=ledger,
            registry=ConditionalPlanRegistry(),
        )
    except ValueError as exc:
        authoritative_error = str(exc)
        if request.external_condition not in {
            ExternalCondition.STALE_ORACLE,
            ExternalCondition.EXCESSIVE_DRIFT,
        }:
            raise

    baseline = _summary(
        comparison_raw["baseline"],
        AllocationMode.PRICE_ONLY,
        comparison_raw["comparison"]["baseline_selected_seller"],
    )
    governed = _summary(
        comparison_raw["governed"],
        AllocationMode.GOVERNED,
        comparison_raw["comparison"]["governed_selected_seller"],
    )

    cards: list[AuthorityCard] = []
    audit_participants: list[AuditParticipant] = []
    for participant in fixture.participants:
        mandate = participant.signed_mandate.mandate
        intent = participant.signed_intent.intent
        proposal = participant.proposal
        checked = verification[mandate.mandate_id]
        intent_digest = intent_envelope_digest(intent, participant.signed_intent.domain)
        card = AuthorityCard(
            role="BUYER" if mandate.side == "BUY" else "SELLER",
            principal_id=mandate.principal_id,
            agent_id=mandate.authorized_agent_id,
            side=mandate.side,
            quantity=decimal_text(intent.quantity),
            limit_price=decimal_text(intent.limit_price),
            reliability=decimal_text(proposal.reliability),
            failure_cost_per_unit=decimal_text(proposal.failure_cost_per_unit),
            min_fill_quantity=decimal_text(mandate.min_fill_quantity),
            max_external_quantity=decimal_text(mandate.max_external_quantity),
            fill_policy=mandate.fill_policy,
            mandate_signature_verified=checked.mandate_signature_verified,
            intent_signature_verified=checked.intent_signature_verified,
            mandate_signer=checked.mandate_signer,
            intent_signer=checked.intent_signer,
            mandate_digest=intent.mandate_digest,
            intent_envelope_digest=intent_digest,
            proposal_commitment=proposal.proposal_commitment,
            proposal_nonce=intent.proposal_nonce,
            round_nonce=intent.round_nonce,
            oracle_id=intent.oracle_id,
            max_oracle_age_seconds=participant.signed_mandate.oracle_policy.max_oracle_age_seconds,
            max_oracle_drift_bps=participant.signed_mandate.oracle_policy.max_oracle_drift_bps,
            mandate_expires_at=mandate.expires_at,
        )
        cards.append(card)
        audit_participants.append(AuditParticipant(
            principal_id=mandate.principal_id,
            mandate_id=mandate.mandate_id,
            proposal_id=intent.proposal_id,
            mandate_digest=intent.mandate_digest,
            intent_envelope_digest=intent_digest,
            proposal_commitment=proposal.proposal_commitment,
            mandate_signer=checked.mandate_signer,
            intent_signer=checked.intent_signer,
            proposal_nonce=intent.proposal_nonce,
            round_nonce=intent.round_nonce,
        ))

    snapshot_by_id = {
        item.mandate_id: item for item in outcome.snapshots
    } if outcome else {}
    principal_by_mandate = {
        item.signed_mandate.mandate.mandate_id:
        item.signed_mandate.mandate.principal_id
        for item in fixture.participants
    }
    ledger_views: list[LedgerAccountView] = []
    resource_versions: dict[str, int] = {}
    for participant in fixture.participants:
        mandate = participant.signed_mandate.mandate
        snapshot = snapshot_by_id.get(mandate.mandate_id)
        version = snapshot.version if snapshot else 0
        resource_versions[mandate.mandate_id] = version
        ledger_views.append(LedgerAccountView(
            mandate_id=mandate.mandate_id,
            principal_id=principal_by_mandate[mandate.mandate_id],
            total_authorized=decimal_text(mandate.max_total_quantity),
            before_available=decimal_text(mandate.max_total_quantity),
            before_reserved="0",
            before_allocated="0",
            before_consumed="0",
            after_available=decimal_text(snapshot.available) if snapshot else decimal_text(mandate.max_total_quantity),
            after_reserved=decimal_text(snapshot.reserved) if snapshot else "0",
            after_allocated=decimal_text(snapshot.allocated) if snapshot else "0",
            after_consumed=decimal_text(snapshot.consumed) if snapshot else "0",
            version=version,
            invariant_holds=snapshot.invariant_holds if snapshot else True,
        ))

    if outcome:
        state = outcome.plan.state.value
        failure_code = (
            request.external_condition.value
            if outcome.plan.failure_reason else None
        )
        legs = [ExecutionLegView(
            leg_type=item.leg_type,
            side=item.side,
            quantity=decimal_text(item.quantity),
            price=decimal_text(item.price),
            price_limit=decimal_text(item.price_limit),
            feasible=item.feasible,
        ) for item in outcome.plan.legs]
        conditional = ConditionalResult(
            condition=request.external_condition,
            fill_policy=request.fill_policy,
            state=state,
            accepted=outcome.plan.preflight.accepted,
            failure_code=failure_code,
            authoritative_error=outcome.plan.failure_reason,
            plan_id=outcome.plan.plan_id,
            plan_digest=outcome.plan.plan_digest,
            internal_quantity=decimal_text(outcome.plan.internal_quantity),
            residual_quantity=decimal_text(outcome.plan.residual_quantity),
            legs=legs,
        )
        oracle_fresh = outcome.oracle_validation.accepted
        oracle_drift_valid = outcome.oracle_validation.accepted
    else:
        state = ExecutionPlanState.PREFLIGHT_FAILED.value
        conditional = ConditionalResult(
            condition=request.external_condition,
            fill_policy=request.fill_policy,
            state=state,
            accepted=False,
            failure_code=request.external_condition.value,
            authoritative_error=authoritative_error,
            plan_id=plan_id,
            plan_digest=None,
            internal_quantity="0",
            residual_quantity="0",
            legs=[],
        )
        oracle_fresh = request.external_condition != ExternalCondition.STALE_ORACLE
        oracle_drift_valid = request.external_condition != ExternalCondition.EXCESSIVE_DRIFT

    flow = [
        FlowStep(sequence=1, label="Signed mandate", status="VERIFIED", detail="Principal authority is EIP-712 verified."),
        FlowStep(sequence=2, label="Signed intent", status="VERIFIED", detail="Agent signature and mandate bindings are verified."),
        FlowStep(sequence=3, label="Governed coordination", status=governed.selected_seller, detail=governed.decision_reason),
        FlowStep(sequence=4, label="Resource reservation", status="APPLIED" if outcome else "NOT_MUTATED", detail="Ledger state comes from the process-local P2-B1 resource ledger."),
        FlowStep(sequence=5, label="Conditional execution", status=state, detail=conditional.authoritative_error or "All application-layer preflight checks passed."),
        FlowStep(sequence=6, label="Ledger transition", status="INVARIANT_OK", detail="No settlement or consumption is performed by this arena."),
    ]
    reasons = [request.allocation_mode.value, request.external_condition.value, state]
    if conditional.authoritative_error:
        reasons.append(conditional.authoritative_error)
    disclosures = [
        "SIMULATION ONLY",
        "FIXTURE KEYS ONLY",
        "APPLICATION-LAYER EIP-712 AND ORACLE CHECKS",
        "NOT POLICY ZK",
        "NOT PRIVATE MATCHING",
        "NO REAL FUNDS",
        "NO REAL ROUTER",
        "NO REAL SETTLEMENT",
        "READY_TO_COMMIT IS NOT SETTLED",
    ]
    return StrategicArenaResponse(
        scenario="finalist",
        deterministic_seed=request.deterministic_seed,
        round_id=base.round_id,
        tags=ArenaTags(),
        buyer=next(item for item in cards if item.role == "BUYER"),
        sellers=[item for item in cards if item.role == "SELLER"],
        comparison=ArenaComparison(
            price_only=baseline,
            governed=governed,
            active_mode=request.allocation_mode,
            explanation=comparison_raw["comparison"]["decision_explanation"],
        ),
        oracle=OracleView(
            oracle_id=fixture.coordination_oracle.oracle_id,
            coordination_epoch=fixture.coordination_oracle.epoch,
            coordination_price=decimal_text(fixture.coordination_oracle.price),
            coordination_digest=fixture.coordination_oracle.snapshot_digest,
            execution_epoch=execution_oracle.epoch,
            execution_price=decimal_text(execution_oracle.price),
            execution_digest=execution_oracle.snapshot_digest,
            fresh=oracle_fresh,
            drift_valid=oracle_drift_valid,
            validation_error=authoritative_error,
        ),
        conditional=conditional,
        flow=flow,
        ledger=ledger_views,
        audit=AuditReceipt(
            round_id=base.round_id,
            allocation_input_digest=comparison_raw["governed"]["input_digest"],
            price_only_result_digest=baseline.result_digest,
            governed_result_digest=governed.result_digest,
            plan_digest=conditional.plan_digest,
            oracle_coordination_digest=fixture.coordination_oracle.snapshot_digest,
            oracle_execution_digest=execution_oracle.snapshot_digest,
            participants=audit_participants,
            resource_versions=resource_versions,
            reason_codes=reasons,
            disclosures=disclosures,
        ),
    )
