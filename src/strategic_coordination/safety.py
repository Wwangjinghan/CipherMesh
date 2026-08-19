"""Thin P2-B1 adapter between resource reservations and the pure P2-A kernel."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, Sequence

from .mechanism import allocate_governed_strategic
from .models import (
    AgentProposal,
    AllocationResult,
    MarketContext,
    MechanismConfig,
    SandboxMandate,
    ZERO,
)
from .protocol import DelegationMandateV1, IntentReservationRequest
from .resource_ledger import InMemoryResourceLedger, LedgerSnapshot, ResourceReservation


@dataclass(frozen=True, slots=True)
class ResourceSafeAllocation:
    allocation: AllocationResult
    reservations: tuple[ResourceReservation, ...]
    snapshots: tuple[LedgerSnapshot, ...]


def _validate_binding(
    proposal: AgentProposal,
    mandate: DelegationMandateV1,
    sandbox_mandate: SandboxMandate,
) -> None:
    bindings = {
        "MANDATE_ID_MISMATCH": proposal.mandate_id == mandate.mandate_id == sandbox_mandate.mandate_id,
        "PRINCIPAL_MISMATCH": proposal.principal_id == mandate.principal_id == sandbox_mandate.principal_id,
        "AGENT_MISMATCH": proposal.agent_id == mandate.authorized_agent_id == sandbox_mandate.agent_id,
        "ASSET_MISMATCH": proposal.asset == mandate.asset == sandbox_mandate.asset,
        "SIDE_MISMATCH": proposal.side == mandate.side == sandbox_mandate.side,
    }
    failures = [code for code, valid in bindings.items() if not valid]
    if failures:
        raise ValueError(",".join(failures))
    if proposal.quantity > mandate.max_total_quantity:
        raise ValueError("MANDATE_QUANTITY_EXCEEDED")
    if proposal.expires_at > mandate.expires_at:
        raise ValueError("PROPOSAL_EXPIRY_EXCEEDS_MANDATE")
    if proposal.side == "BUY" and proposal.bid_or_ask_price > mandate.limit_price:
        raise ValueError("BUY_LIMIT_PRICE_EXCEEDED")
    if proposal.side == "SELL" and proposal.bid_or_ask_price < mandate.limit_price:
        raise ValueError("SELL_LIMIT_PRICE_NOT_MET")


def allocate_governed_with_resource_safety(
    *,
    round_id: str,
    mandates: Sequence[DelegationMandateV1],
    sandbox_mandates: Sequence[SandboxMandate],
    proposals: Sequence[AgentProposal],
    proposal_salts: Mapping[str, str],
    market: MarketContext,
    config: MechanismConfig,
    now: int,
    reservation_ids: Mapping[str, str],
    proposal_nonces: Mapping[str, str],
    round_nonces: Mapping[str, str],
) -> ResourceSafeAllocation:
    """Reserve before eligibility, allocate selected quantities, release the rest.

    This adapter performs no execution or settlement. The P2-A allocator remains
    side-effect free and knows nothing about this ledger.
    """
    mandate_by_id = {item.mandate_id: item for item in mandates}
    sandbox_by_id = {item.mandate_id: item for item in sandbox_mandates}
    if len(mandate_by_id) != len(mandates) or len(sandbox_by_id) != len(sandbox_mandates):
        raise ValueError("duplicate mandate_id is forbidden")
    required_proposal_ids = {item.proposal_id for item in proposals}
    for name, values in (
        ("reservation_ids", reservation_ids),
        ("proposal_nonces", proposal_nonces),
        ("round_nonces", round_nonces),
    ):
        if set(values) != required_proposal_ids:
            raise ValueError(f"{name} must bind every proposal exactly once")

    ledger = InMemoryResourceLedger()
    for mandate in sorted(mandates, key=lambda item: item.mandate_id):
        ledger.register_mandate(mandate)

    reservations: dict[str, ResourceReservation] = {}
    eligible: list[AgentProposal] = []
    for proposal in sorted(proposals, key=lambda item: item.proposal_id):
        try:
            mandate = mandate_by_id[proposal.mandate_id]
            sandbox_mandate = sandbox_by_id[proposal.mandate_id]
        except KeyError as exc:
            raise ValueError("MANDATE_NOT_FOUND") from exc
        _validate_binding(proposal, mandate, sandbox_mandate)
        reservation = ledger.reserve(
            IntentReservationRequest(
                reservation_id=reservation_ids[proposal.proposal_id],
                mandate_id=proposal.mandate_id,
                proposal_id=proposal.proposal_id,
                round_id=round_id,
                principal_id=proposal.principal_id,
                agent_id=proposal.agent_id,
                asset=proposal.asset,
                side=proposal.side,
                quantity=proposal.quantity,
                proposal_nonce=proposal_nonces[proposal.proposal_id],
                round_nonce=round_nonces[proposal.proposal_id],
                expires_at=proposal.expires_at,
                expected_ledger_version=ledger.snapshot(proposal.mandate_id).version,
            ),
            now=now,
        )
        reservations[proposal.proposal_id] = reservation
        eligible.append(proposal)

    allocation = allocate_governed_strategic(
        round_id=round_id,
        mandates=sandbox_mandates,
        proposals=eligible,
        proposal_salts=proposal_salts,
        market=market,
        config=config,
    )
    allocated_by_proposal: dict[str, Decimal] = {}
    for line in allocation.allocation_lines:
        allocated_by_proposal[line.buyer_proposal_id] = (
            allocated_by_proposal.get(line.buyer_proposal_id, ZERO) + line.quantity
        )
        allocated_by_proposal[line.seller_proposal_id] = (
            allocated_by_proposal.get(line.seller_proposal_id, ZERO) + line.quantity
        )

    # Validate the complete transition plan before mutating any post-allocation state.
    for proposal in eligible:
        amount = allocated_by_proposal.get(proposal.proposal_id, ZERO)
        if amount == ZERO:
            continue
        mandate = mandate_by_id[proposal.mandate_id]
        residual = proposal.quantity - amount
        if amount < mandate.min_fill_quantity:
            raise ValueError("ALLOCATION_BELOW_MIN_FILL")
        if mandate.fill_policy == "FILL_OR_KILL" and residual != ZERO:
            raise ValueError("FILL_OR_KILL_PARTIAL_ALLOCATION")
        if residual > mandate.max_external_quantity:
            raise ValueError("EXTERNAL_RESIDUAL_EXCEEDS_MANDATE")

    for proposal in sorted(eligible, key=lambda item: item.proposal_id):
        reservation_id = reservations[proposal.proposal_id].reservation_id
        expected_version = ledger.snapshot(proposal.mandate_id).version
        amount = allocated_by_proposal.get(proposal.proposal_id, ZERO)
        if amount == ZERO:
            reservations[proposal.proposal_id] = ledger.release(
                reservation_id, expected_version=expected_version
            )
            continue
        residual = proposal.quantity - amount
        reservations[proposal.proposal_id] = ledger.allocate(
            reservation_id,
            amount,
            expected_version=expected_version,
            external_residual_pending=residual > ZERO,
        )

    snapshots = tuple(
        ledger.snapshot(item.mandate_id)
        for item in sorted(mandates, key=lambda item: item.mandate_id)
    )
    return ResourceSafeAllocation(
        allocation=allocation,
        reservations=tuple(reservations[key] for key in sorted(reservations)),
        snapshots=snapshots,
    )
