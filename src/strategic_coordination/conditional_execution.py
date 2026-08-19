"""Signed conditional planning over the P2-B1 in-memory Resource Ledger."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from threading import RLock
from typing import Callable, Literal, Mapping, Sequence

from pydantic import Field, field_validator, model_validator

from .digest import engineering_digest
from .mechanism import allocate_governed_strategic
from .models import (
    AgentProposal,
    AllocationResult,
    ClosedModel,
    MarketContext,
    MechanismConfig,
    SandboxMandate,
    ZERO,
    strict_decimal,
)
from .oracle import (
    OracleSnapshotV1,
    OracleValidationResult,
    validate_oracle_transition,
)
from .protocol import IntentReservationRequest
from .protocol import mandate_digest
from .resource_ledger import InMemoryResourceLedger, LedgerSnapshot, ResourceReservation
from .signed_protocol import (
    AuthorityChainVerification,
    IntentEIP712Domain,
    MandateEIP712Domain,
    SignedDelegationMandateV1,
    SignedIntentEnvelopeV1,
    verify_authority_chain,
)


class ExecutionPlanState(str, Enum):
    DRAFT = "DRAFT"
    PREFLIGHT_FAILED = "PREFLIGHT_FAILED"
    READY_TO_COMMIT = "READY_TO_COMMIT"
    PARTIAL_INTERNAL_ONLY = "PARTIAL_INTERNAL_ONLY"
    ABORTED_AND_RELEASED = "ABORTED_AND_RELEASED"
    EXPIRED = "EXPIRED"


class ExecutionLegV1(ClosedModel):
    leg_type: Literal["INTERNAL", "EXTERNAL_RESIDUAL"]
    asset: str
    side: Literal["BUY", "SELL"]
    quantity: Decimal
    price: Decimal
    price_limit: Decimal
    feasible: bool

    @field_validator("quantity", "price", "price_limit", mode="before")
    @classmethod
    def positive_decimals(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name, positive=True)


class ExecutionPreflightResult(ClosedModel):
    oracle_fresh: bool
    oracle_epoch_valid: bool
    oracle_drift_valid: bool
    deadline_valid: bool
    external_price_valid: bool
    all_required_reservations_valid: bool
    accepted: bool
    failure_reason: str | None = None


class ConditionalExecutionPlanV1(ClosedModel):
    schema_version: Literal["1"] = "1"
    plan_id: str = Field(min_length=1, max_length=128)
    plan_digest: str = Field(min_length=64, max_length=64)
    round_id: str
    selected_buyer: str
    selected_seller: str
    internal_quantity: Decimal
    residual_quantity: Decimal
    internal_price: Decimal
    external_price_limit: Decimal
    coordination_oracle_digest: str
    execution_oracle_digest: str
    fill_policy: Literal["PARTIAL_OK", "ALL_OR_NONE"]
    deadline: int = Field(ge=0, le=2**63 - 1)
    required_reservations: tuple[str, ...]
    legs: tuple[ExecutionLegV1, ...]
    preflight: ExecutionPreflightResult
    state: ExecutionPlanState
    failure_reason: str | None = None

    @model_validator(mode="after")
    def plan_state_is_consistent(self) -> "ConditionalExecutionPlanV1":
        if self.internal_quantity <= ZERO or self.residual_quantity < ZERO:
            raise ValueError("plan quantities are invalid")
        if self.state == ExecutionPlanState.READY_TO_COMMIT and not self.preflight.accepted:
            raise ValueError("READY_TO_COMMIT requires accepted preflight")
        if self.state != ExecutionPlanState.READY_TO_COMMIT and self.preflight.accepted:
            raise ValueError("only READY_TO_COMMIT may have accepted preflight")
        return self


class SignedConditionalParticipant(ClosedModel):
    signed_mandate: SignedDelegationMandateV1
    signed_intent: SignedIntentEnvelopeV1
    expected_principal_address: str
    sandbox_mandate: SandboxMandate
    proposal: AgentProposal
    proposal_salt: str
    reservation_id: str


@dataclass(frozen=True, slots=True)
class ConditionalExecutionOutcome:
    plan: ConditionalExecutionPlanV1
    allocation: AllocationResult
    authority_chain: tuple[AuthorityChainVerification, ...]
    oracle_validation: OracleValidationResult
    reservations: tuple[ResourceReservation, ...]
    snapshots: tuple[LedgerSnapshot, ...]


class PlanConflictError(ValueError):
    pass


class ConditionalPlanRegistry:
    """Process-local idempotency guard; it is not durable or distributed."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._outcomes: dict[str, tuple[str, ConditionalExecutionOutcome]] = {}

    def execute(
        self,
        plan_id: str,
        input_digest: str,
        builder: Callable[[], ConditionalExecutionOutcome],
    ) -> ConditionalExecutionOutcome:
        with self._lock:
            existing = self._outcomes.get(plan_id)
            if existing is not None:
                if existing[0] != input_digest:
                    raise PlanConflictError("PLAN_ID_CONFLICT")
                return existing[1]
            outcome = builder()
            self._outcomes[plan_id] = (input_digest, outcome)
            return outcome


def _validate_signed_proposal_binding(participant: SignedConditionalParticipant) -> None:
    intent = participant.signed_intent.intent
    proposal = participant.proposal
    mandate = participant.signed_mandate.mandate
    sandbox = participant.sandbox_mandate
    bindings = {
        "PROPOSAL_ID_MISMATCH": intent.proposal_id == proposal.proposal_id,
        "PROPOSAL_MANDATE_MISMATCH": intent.mandate_id == proposal.mandate_id,
        "PROPOSAL_PRINCIPAL_MISMATCH": intent.principal_id == proposal.principal_id,
        "PROPOSAL_AGENT_MISMATCH": intent.agent_id == proposal.agent_id,
        "PROPOSAL_ROUND_MISMATCH": intent.round_id == proposal.round_id,
        "PROPOSAL_ASSET_MISMATCH": intent.asset == proposal.asset,
        "PROPOSAL_SIDE_MISMATCH": intent.side == proposal.side,
        "PROPOSAL_QUANTITY_MISMATCH": intent.quantity == proposal.quantity,
        "PROPOSAL_PRICE_MISMATCH": intent.limit_price == proposal.bid_or_ask_price,
        "PROPOSAL_EXPIRY_MISMATCH": intent.expires_at == proposal.expires_at,
        "SANDBOX_MANDATE_MISMATCH": mandate.mandate_id == sandbox.mandate_id,
    }
    failures = [code for code, valid in bindings.items() if not valid]
    if failures:
        raise ValueError(",".join(failures))


def _plan_digest(values: dict) -> str:
    return engineering_digest({"conditional_execution_plan_v1": values})


def _build_plan(**values) -> ConditionalExecutionPlanV1:
    digest_values = {
        key: (
            [item.public_dict() for item in value]
            if key == "legs" else value.public_dict()
            if key == "preflight" else value.value
            if key == "state" else value
        )
        for key, value in values.items()
    }
    return ConditionalExecutionPlanV1(
        **values,
        plan_digest=_plan_digest(digest_values),
    )


def execute_signed_conditional_plan(
    *,
    plan_id: str,
    participants: Sequence[SignedConditionalParticipant],
    coordination_oracle: OracleSnapshotV1,
    execution_oracle: OracleSnapshotV1,
    external_quote_price: object,
    validation_time: int,
    deadline: int,
    expected_mandate_domain: MandateEIP712Domain,
    expected_intent_domain: IntentEIP712Domain,
    market: MarketContext,
    config: MechanismConfig,
    ledger: InMemoryResourceLedger,
    registry: ConditionalPlanRegistry,
) -> ConditionalExecutionOutcome:
    quote = strict_decimal(external_quote_price, field="external_quote_price", positive=True)
    if not participants:
        raise ValueError("at least one signed participant is required")
    participant_values = [item.public_dict() for item in participants]
    input_digest = engineering_digest({
        "plan_id": plan_id,
        "participants": sorted(participant_values, key=lambda item: item["proposal"]["proposal_id"]),
        "coordination_oracle": coordination_oracle.public_dict(),
        "execution_oracle": execution_oracle.public_dict(),
        "external_quote_price": quote,
        "validation_time": validation_time,
        "deadline": deadline,
        "mandate_domain": expected_mandate_domain.public_dict(),
        "intent_domain": expected_intent_domain.public_dict(),
        "market": market.public_dict(),
        "config": config.public_dict(),
    })

    def build() -> ConditionalExecutionOutcome:
        if validation_time >= deadline:
            raise ValueError("EXECUTION_PLAN_DEADLINE_EXPIRED")
        proposal_ids = [item.proposal.proposal_id for item in participants]
        mandate_ids = [item.signed_mandate.mandate.mandate_id for item in participants]
        if len(set(proposal_ids)) != len(proposal_ids) or len(set(mandate_ids)) != len(mandate_ids):
            raise ValueError("duplicate participant identifier")

        authority: list[AuthorityChainVerification] = []
        oracle_results: list[OracleValidationResult] = []
        for participant in participants:
            verified = verify_authority_chain(
                participant.signed_mandate,
                participant.signed_intent,
                validation_time=validation_time,
                expected_principal_address=participant.expected_principal_address,
                expected_mandate_domain=expected_mandate_domain,
                expected_intent_domain=expected_intent_domain,
            )
            _validate_signed_proposal_binding(participant)
            intent = participant.signed_intent.intent
            oracle_results.append(validate_oracle_transition(
                coordination_oracle,
                execution_oracle,
                participant.signed_mandate.oracle_policy,
                market_id=intent.market_id,
                asset=intent.asset,
                validation_time=validation_time,
                expected_coordination_epoch=intent.oracle_epoch,
                expected_coordination_digest=intent.oracle_snapshot_digest,
            ))
            authority.append(verified)

        # Registration, nonce consumption and reservation begin only after every
        # signature, binding and Oracle check above has succeeded.
        for participant in sorted(participants, key=lambda item: item.signed_mandate.mandate.mandate_id):
            mandate = participant.signed_mandate.mandate
            if ledger.has_mandate(mandate.mandate_id):
                if ledger.snapshot(mandate.mandate_id).mandate_digest != mandate_digest(mandate):
                    raise ValueError("REGISTERED_MANDATE_DIGEST_MISMATCH")
            else:
                ledger.register_mandate(mandate)

        reservations: dict[str, ResourceReservation] = {}
        for participant in sorted(participants, key=lambda item: item.proposal.proposal_id):
            intent = participant.signed_intent.intent
            reservation = ledger.reserve(
                IntentReservationRequest(
                    reservation_id=participant.reservation_id,
                    mandate_id=intent.mandate_id,
                    proposal_id=intent.proposal_id,
                    round_id=intent.round_id,
                    principal_id=intent.principal_id,
                    agent_id=intent.agent_id,
                    asset=intent.asset,
                    side=intent.side,
                    quantity=intent.quantity,
                    proposal_nonce=intent.proposal_nonce,
                    round_nonce=intent.round_nonce,
                    expires_at=intent.expires_at,
                    expected_ledger_version=ledger.snapshot(intent.mandate_id).version,
                ),
                now=validation_time,
            )
            reservations[intent.proposal_id] = reservation

        proposals = tuple(item.proposal for item in participants)
        allocation = allocate_governed_strategic(
            round_id=participants[0].signed_intent.intent.round_id,
            mandates=tuple(item.sandbox_mandate for item in participants),
            proposals=proposals,
            proposal_salts={item.proposal.proposal_id: item.proposal_salt for item in participants},
            market=market,
            config=config,
        )
        allocated: dict[str, Decimal] = {}
        for line in allocation.allocation_lines:
            allocated[line.buyer_proposal_id] = allocated.get(line.buyer_proposal_id, ZERO) + line.quantity
            allocated[line.seller_proposal_id] = allocated.get(line.seller_proposal_id, ZERO) + line.quantity

        by_proposal = {item.proposal.proposal_id: item for item in participants}
        for proposal_id, amount in allocated.items():
            participant = by_proposal[proposal_id]
            mandate = participant.signed_mandate.mandate
            residual = participant.proposal.quantity - amount
            if amount < mandate.min_fill_quantity:
                raise ValueError("ALLOCATION_BELOW_MIN_FILL")
            if residual > mandate.max_external_quantity:
                raise ValueError("EXTERNAL_RESIDUAL_EXCEEDS_MANDATE")
        for proposal_id in sorted(by_proposal):
            participant = by_proposal[proposal_id]
            mandate_id = participant.signed_mandate.mandate.mandate_id
            version = ledger.snapshot(mandate_id).version
            amount = allocated.get(proposal_id, ZERO)
            if amount == ZERO:
                reservations[proposal_id] = ledger.release(
                    participant.reservation_id, expected_version=version
                )
            else:
                residual = participant.proposal.quantity - amount
                reservations[proposal_id] = ledger.allocate(
                    participant.reservation_id,
                    amount,
                    expected_version=version,
                    external_residual_pending=residual > ZERO,
                )

        if not allocation.allocation_lines:
            raise ValueError("NO_GOVERNED_ALLOCATION")
        line = allocation.allocation_lines[0]
        buyer_participant = by_proposal[line.buyer_proposal_id]
        seller_participant = by_proposal[line.seller_proposal_id]
        buyer_intent = buyer_participant.signed_intent.intent
        residual = buyer_intent.quantity - line.quantity
        external_price_valid = residual == ZERO or quote <= buyer_intent.limit_price
        preflight_accepted = external_price_valid
        failure_reason = None if external_price_valid else "EXTERNAL_PRICE_LIMIT_EXCEEDED"
        if external_price_valid:
            state = ExecutionPlanState.READY_TO_COMMIT
        elif buyer_intent.fill_policy == "PARTIAL_OK":
            state = ExecutionPlanState.PARTIAL_INTERNAL_ONLY
            buyer_version = ledger.snapshot(buyer_intent.mandate_id).version
            reservations[line.buyer_proposal_id] = ledger.release_residual(
                buyer_participant.reservation_id,
                expected_version=buyer_version,
            )
        else:
            state = ExecutionPlanState.ABORTED_AND_RELEASED
            bundle = (buyer_participant.reservation_id, seller_participant.reservation_id)
            aborted = ledger.abort_bundle(
                bundle,
                expected_versions={
                    buyer_intent.mandate_id: ledger.snapshot(buyer_intent.mandate_id).version,
                    seller_participant.signed_intent.intent.mandate_id: ledger.snapshot(
                        seller_participant.signed_intent.intent.mandate_id
                    ).version,
                },
            )
            aborted_by_id = {item.reservation_id: item for item in aborted}
            reservations[line.buyer_proposal_id] = aborted_by_id[buyer_participant.reservation_id]
            reservations[line.seller_proposal_id] = aborted_by_id[seller_participant.reservation_id]

        preflight = ExecutionPreflightResult(
            oracle_fresh=True,
            oracle_epoch_valid=True,
            oracle_drift_valid=True,
            deadline_valid=True,
            external_price_valid=external_price_valid,
            all_required_reservations_valid=True,
            accepted=preflight_accepted,
            failure_reason=failure_reason,
        )
        legs = (
            ExecutionLegV1(
                leg_type="INTERNAL",
                asset=buyer_intent.asset,
                side="BUY",
                quantity=line.quantity,
                price=line.internal_price,
                price_limit=buyer_intent.limit_price,
                feasible=True,
            ),
            ExecutionLegV1(
                leg_type="EXTERNAL_RESIDUAL",
                asset=buyer_intent.asset,
                side="BUY",
                quantity=residual,
                price=quote,
                price_limit=buyer_intent.limit_price,
                feasible=external_price_valid,
            ),
        )
        plan = _build_plan(
            plan_id=plan_id,
            round_id=buyer_intent.round_id,
            selected_buyer=buyer_intent.principal_id,
            selected_seller=seller_participant.signed_intent.intent.principal_id,
            internal_quantity=line.quantity,
            residual_quantity=residual,
            internal_price=line.internal_price,
            external_price_limit=buyer_intent.limit_price,
            coordination_oracle_digest=coordination_oracle.snapshot_digest,
            execution_oracle_digest=execution_oracle.snapshot_digest,
            fill_policy=buyer_intent.fill_policy,
            deadline=deadline,
            required_reservations=bundle if state == ExecutionPlanState.ABORTED_AND_RELEASED else (
                buyer_participant.reservation_id,
                seller_participant.reservation_id,
            ),
            legs=legs,
            preflight=preflight,
            state=state,
            failure_reason=failure_reason,
        )
        snapshots = tuple(
            ledger.snapshot(item.signed_mandate.mandate.mandate_id)
            for item in sorted(participants, key=lambda item: item.signed_mandate.mandate.mandate_id)
        )
        return ConditionalExecutionOutcome(
            plan=plan,
            allocation=allocation,
            authority_chain=tuple(authority),
            oracle_validation=oracle_results[0],
            reservations=tuple(reservations[key] for key in sorted(reservations)),
            snapshots=snapshots,
        )

    return registry.execute(plan_id, input_digest, build)
