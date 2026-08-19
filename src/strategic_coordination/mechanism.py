"""Pure deterministic allocation kernels for the finalist P2-A sandbox.

The baseline ranks feasible pairs by price only. The governed allocator ranks
the same feasible pair set by:

    gross declared surplus
    - failure_penalty_weight * expected failure cost
    - external_exposure_penalty_weight * external execution cost

Declared utility is a deterministic Fixture comparison, not profit or social
welfare. Neither mechanism is claimed to be incentive compatible, truthful,
Nash, private matching, or a policy ZK proof.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Callable, Mapping, Sequence

from .digest import engineering_digest, mechanism_input_digest, proposal_commitment
from .models import (
    AgentProposal,
    AllocationLine,
    AllocationResult,
    MarketContext,
    MechanismConfig,
    SandboxMandate,
    ZERO,
)


DISCLOSURE = (
    "SIMULATION ONLY",
    "APPLICATION-LAYER COMMITMENTS",
    "NOT POLICY ZK",
    "NOT PRIVATE MATCHING",
    "NO REAL FUNDS",
    "NO CLAIM OF INCENTIVE COMPATIBILITY",
)


@dataclass(frozen=True, slots=True)
class _Candidate:
    buyer: AgentProposal
    seller: AgentProposal
    line: AllocationLine
    external_residual: Decimal


def _quantized_midpoint(bid: Decimal, ask: Decimal, tick: Decimal) -> Decimal:
    midpoint = (bid + ask) / Decimal("2")
    ticks = (midpoint / tick).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
    return ticks * tick


def _proposal_rejection_reasons(
    proposal: AgentProposal,
    mandate: SandboxMandate | None,
    *,
    round_id: str,
    market: MarketContext,
    salt: str | None,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if mandate is None:
        return ("MANDATE_NOT_FOUND",)
    bindings = {
        "MANDATE_PRINCIPAL_MISMATCH": proposal.principal_id == mandate.principal_id,
        "MANDATE_AGENT_MISMATCH": proposal.agent_id == mandate.agent_id,
        "MANDATE_ASSET_MISMATCH": proposal.asset == mandate.asset,
        "MANDATE_SIDE_MISMATCH": proposal.side == mandate.side,
        "ROUND_MISMATCH": proposal.round_id == round_id,
        "MARKET_ASSET_MISMATCH": proposal.asset == market.asset,
    }
    reasons.extend(code for code, valid in bindings.items() if not valid)
    if proposal.quantity > mandate.maximum_quantity:
        reasons.append("MANDATE_QUANTITY_EXCEEDED")
    if not mandate.price_floor <= proposal.bid_or_ask_price <= mandate.price_ceiling:
        reasons.append("MANDATE_PRICE_BOUNDARY_VIOLATION")
    if market.as_of >= mandate.valid_until:
        reasons.append("MANDATE_EXPIRED")
    if market.as_of >= proposal.expires_at:
        reasons.append("PROPOSAL_EXPIRED")
    expected_outside = (
        market.external_buy_price if proposal.side == "BUY"
        else market.external_sell_price
    )
    if mandate.outside_market_price != expected_outside:
        reasons.append("OUTSIDE_MARKET_SNAPSHOT_MISMATCH")
    if salt is None:
        reasons.append("COMMITMENT_REVEAL_MISSING")
    elif proposal_commitment(proposal, salt) != proposal.proposal_commitment:
        reasons.append("COMMITMENT_MISMATCH")
    return tuple(sorted(set(reasons)))


def _candidate(
    buyer: AgentProposal,
    seller: AgentProposal,
    market: MarketContext,
    config: MechanismConfig,
) -> _Candidate | None:
    if buyer.bid_or_ask_price < seller.bid_or_ask_price:
        return None
    quantity = min(buyer.quantity, seller.quantity)
    if quantity < buyer.quantity and not buyer.acceptable_partial_fill:
        return None
    if quantity < seller.quantity and not seller.acceptable_partial_fill:
        return None
    internal_price = _quantized_midpoint(
        buyer.bid_or_ask_price, seller.bid_or_ask_price, config.price_tick
    )
    external_cost = market.external_fee_per_unit + market.external_slippage_per_unit
    buyer_utility = (
        market.external_buy_price - internal_price - external_cost
    ) * quantity
    seller_utility = (
        internal_price - market.external_sell_price - external_cost
    ) * quantity
    if buyer_utility < ZERO or seller_utility < ZERO:
        return None
    success_probability = min(buyer.reliability, seller.reliability)
    expected_failure_cost = (
        (Decimal("1") - success_probability)
        * (buyer.failure_cost_per_unit + seller.failure_cost_per_unit)
        * quantity
    )
    weighted_failure_penalty = (
        config.failure_penalty_weight * expected_failure_cost
    )
    external_residual = (
        buyer.quantity - quantity + seller.quantity - quantity
    )
    external_exposure_penalty = (
        config.external_exposure_penalty_weight
        * external_cost
        * external_residual
    )
    gross = buyer_utility + seller_utility
    risk_adjusted = gross - weighted_failure_penalty - external_exposure_penalty
    return _Candidate(
        buyer=buyer,
        seller=seller,
        external_residual=external_residual,
        line=AllocationLine(
            buyer_proposal_id=buyer.proposal_id,
            seller_proposal_id=seller.proposal_id,
            quantity=quantity,
            internal_price=internal_price,
            buyer_utility=buyer_utility,
            seller_utility=seller_utility,
            gross_declared_surplus=gross,
            pair_success_probability=success_probability,
            expected_failure_cost=expected_failure_cost,
            weighted_failure_penalty=weighted_failure_penalty,
            external_exposure_penalty=external_exposure_penalty,
            risk_adjusted_surplus=risk_adjusted,
        ),
    )


def _allocate(
    *,
    mechanism: str,
    round_id: str,
    mandates: Sequence[SandboxMandate],
    proposals: Sequence[AgentProposal],
    proposal_salts: Mapping[str, str],
    market: MarketContext,
    config: MechanismConfig,
    sort_key: Callable[[_Candidate], tuple],
) -> AllocationResult:
    mandate_ids = [item.mandate_id for item in mandates]
    proposal_ids = [item.proposal_id for item in proposals]
    if len(set(mandate_ids)) != len(mandate_ids):
        raise ValueError("duplicate mandate_id is forbidden")
    if len(set(proposal_ids)) != len(proposal_ids):
        raise ValueError("duplicate proposal_id is forbidden")
    by_mandate = {item.mandate_id: item for item in mandates}
    reasons = {
        item.proposal_id: _proposal_rejection_reasons(
            item,
            by_mandate.get(item.mandate_id),
            round_id=round_id,
            market=market,
            salt=proposal_salts.get(item.proposal_id),
        )
        for item in proposals
    }
    eligible = [item for item in proposals if not reasons[item.proposal_id]]
    buyers = [item for item in eligible if item.side == "BUY"]
    sellers = [item for item in eligible if item.side == "SELL"]
    candidates = [
        candidate
        for buyer in buyers
        for seller in sellers
        if (candidate := _candidate(buyer, seller, market, config)) is not None
    ]
    candidates.sort(key=sort_key)

    selected: list[_Candidate] = []
    selected_buyers: set[str] = set()
    selected_sellers: set[str] = set()
    for candidate in candidates:
        new_buyer = candidate.buyer.proposal_id not in selected_buyers
        new_seller = candidate.seller.proposal_id not in selected_sellers
        if new_buyer and len(selected_buyers) >= config.maximum_selected_buyers:
            continue
        if new_seller and len(selected_sellers) >= config.maximum_selected_sellers:
            continue
        # P2-A is deliberately a one-line vertical slice. The explicit limits
        # prevent double allocation until the P2-B resource ledger exists.
        if selected:
            continue
        selected.append(candidate)
        selected_buyers.add(candidate.buyer.proposal_id)
        selected_sellers.add(candidate.seller.proposal_id)

    selected_ids = selected_buyers | selected_sellers
    for item in eligible:
        if item.proposal_id not in selected_ids:
            reasons[item.proposal_id] = (
                "NOT_SELECTED_BY_MECHANISM" if candidates
                else "NO_NONNEGATIVE_UTILITY_MATCH",
            )

    selected_proposals = sorted(
        (item for item in proposals if item.proposal_id in selected_ids),
        key=lambda item: item.proposal_id,
    )
    lines = tuple(item.line for item in selected)
    gross_buy = sum(
        (item.quantity for item in selected_proposals if item.side == "BUY"), ZERO
    )
    gross_sell = sum(
        (item.quantity for item in selected_proposals if item.side == "SELL"), ZERO
    )
    internal_match = sum((line.quantity for line in lines), ZERO)
    residual_buy = gross_buy - internal_match
    residual_sell = gross_sell - internal_match
    externally_avoided = internal_match * Decimal("2")
    gross_flow = gross_buy + gross_sell
    reduction = externally_avoided / gross_flow if gross_flow else ZERO
    proposal_lookup = {item.proposal_id: item for item in proposals}
    utilities: dict[str, Decimal] = {}
    for line in lines:
        buyer = proposal_lookup[line.buyer_proposal_id]
        seller = proposal_lookup[line.seller_proposal_id]
        utilities[buyer.principal_id] = (
            utilities.get(buyer.principal_id, ZERO) + line.buyer_utility
        )
        utilities[seller.principal_id] = (
            utilities.get(seller.principal_id, ZERO) + line.seller_utility
        )
    input_digest = mechanism_input_digest(
        round_id=round_id,
        mandates=mandates,
        proposals=proposals,
        market=market,
        config=config,
    )
    result_values = {
        "mechanism": mechanism,
        "mechanism_version": config.mechanism_version,
        "input_digest": input_digest,
        "selected_proposals": tuple(item.proposal_id for item in selected_proposals),
        "rejected_proposals": tuple(sorted(key for key, value in reasons.items() if value)),
        "rejection_reasons": {
            key: reasons[key] for key in sorted(reasons) if reasons[key]
        },
        "allocation_lines": lines,
        "gross_buy": gross_buy,
        "gross_sell": gross_sell,
        "internal_match": internal_match,
        "residual_buy": residual_buy,
        "residual_sell": residual_sell,
        "external_quantity_avoided": externally_avoided,
        "external_flow_reduction": reduction,
        "participant_utilities": dict(sorted(utilities.items())),
        "gross_declared_surplus": sum(
            (line.gross_declared_surplus for line in lines), ZERO
        ),
        "expected_failure_cost": sum(
            (line.expected_failure_cost for line in lines), ZERO
        ),
        "weighted_failure_penalty": sum(
            (line.weighted_failure_penalty for line in lines), ZERO
        ),
        "external_exposure_penalty": sum(
            (line.external_exposure_penalty for line in lines), ZERO
        ),
        "risk_adjusted_surplus": sum(
            (line.risk_adjusted_surplus for line in lines), ZERO
        ),
        "disclosure": DISCLOSURE,
    }
    digest_payload = {
        key: (
            [item.public_dict() for item in value]
            if key == "allocation_lines" else value
        )
        for key, value in result_values.items()
    }
    return AllocationResult(
        **result_values,
        result_digest=engineering_digest(digest_payload),
    )


def allocate_price_only_baseline(
    *,
    round_id: str,
    mandates: Sequence[SandboxMandate],
    proposals: Sequence[AgentProposal],
    proposal_salts: Mapping[str, str],
    market: MarketContext,
    config: MechanismConfig,
) -> AllocationResult:
    """Select higher bids, then lower asks, ignoring reliability in ranking."""
    return _allocate(
        mechanism="price_only_baseline",
        round_id=round_id,
        mandates=mandates,
        proposals=proposals,
        proposal_salts=proposal_salts,
        market=market,
        config=config,
        sort_key=lambda item: (
            -item.buyer.bid_or_ask_price,
            item.seller.bid_or_ask_price,
            item.buyer.proposal_commitment,
            item.seller.proposal_commitment,
        ),
    )


def allocate_governed_strategic(
    *,
    round_id: str,
    mandates: Sequence[SandboxMandate],
    proposals: Sequence[AgentProposal],
    proposal_salts: Mapping[str, str],
    market: MarketContext,
    config: MechanismConfig,
) -> AllocationResult:
    """Select the feasible pair with the best risk-adjusted Fixture surplus."""
    return _allocate(
        mechanism="governed_strategic",
        round_id=round_id,
        mandates=mandates,
        proposals=proposals,
        proposal_salts=proposal_salts,
        market=market,
        config=config,
        sort_key=lambda item: (
            -item.line.risk_adjusted_surplus,
            item.line.expected_failure_cost,
            item.external_residual,
            item.buyer.proposal_commitment,
            item.seller.proposal_commitment,
        ),
    )
