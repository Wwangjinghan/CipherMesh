"""Authoritative deterministic finalist Fixture for the P2-A sandbox."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .digest import PROPOSAL_COMMITMENT_SCHEME, proposal_commitment
from .mechanism import allocate_governed_strategic, allocate_price_only_baseline
from .models import (
    AgentProposal,
    MarketContext,
    MechanismConfig,
    SandboxMandate,
    decimal_text,
)


@dataclass(frozen=True, slots=True)
class FinalistScenario:
    scenario: str
    seed: int
    round_id: str
    mandates: tuple[SandboxMandate, ...]
    proposals: tuple[AgentProposal, ...]
    proposal_salts: dict[str, str]
    market: MarketContext
    config: MechanismConfig


def _proposal(values: dict, salt: str) -> AgentProposal:
    commitment = proposal_commitment(values, salt)
    return AgentProposal(**values, proposal_commitment=commitment)


def finalist_scenario(seed: int = 17) -> FinalistScenario:
    if seed != 17:
        raise ValueError("the authoritative finalist Fixture supports deterministic seed 17 only")
    round_id = "innovatex-final-strategic-17"
    valid_until = 2_000_000_000
    as_of = 1_786_000_000
    mandates = (
        SandboxMandate(
            mandate_id="sandbox-mandate-a", principal_id="agent-a-principal",
            agent_id="agent-a", asset="BTC", side="BUY",
            maximum_quantity="100", price_floor="0.01", price_ceiling="101",
            valid_until=valid_until, outside_market_price="102",
        ),
        SandboxMandate(
            mandate_id="sandbox-mandate-b", principal_id="agent-b-principal",
            agent_id="agent-b", asset="BTC", side="SELL",
            maximum_quantity="80", price_floor="99", price_ceiling="110",
            valid_until=valid_until, outside_market_price="98",
        ),
        SandboxMandate(
            mandate_id="sandbox-mandate-c", principal_id="agent-c-principal",
            agent_id="agent-c", asset="BTC", side="SELL",
            maximum_quantity="80", price_floor="98.7", price_ceiling="110",
            valid_until=valid_until, outside_market_price="98",
        ),
    )
    salts = {
        "proposal-a-buy": "0x" + "11" * 32,
        "proposal-b-sell": "0x" + "22" * 32,
        "proposal-c-sell": "0x" + "33" * 32,
    }
    common = {
        "round_id": round_id,
        "asset": "BTC",
        "acceptable_partial_fill": True,
        "reliability_fixture_version": "finalist-reliability-v1",
        "expires_at": valid_until,
    }
    proposals = (
        _proposal({
            **common,
            "proposal_id": "proposal-a-buy", "mandate_id": "sandbox-mandate-a",
            "principal_id": "agent-a-principal", "agent_id": "agent-a",
            "side": "BUY", "quantity": Decimal("100"),
            "bid_or_ask_price": Decimal("101"), "reliability": Decimal("0.99"),
            "failure_cost_per_unit": Decimal("0.05"),
        }, salts["proposal-a-buy"]),
        _proposal({
            **common,
            "proposal_id": "proposal-b-sell", "mandate_id": "sandbox-mandate-b",
            "principal_id": "agent-b-principal", "agent_id": "agent-b",
            "side": "SELL", "quantity": Decimal("80"),
            "bid_or_ask_price": Decimal("99"), "reliability": Decimal("0.98"),
            "failure_cost_per_unit": Decimal("0.10"),
        }, salts["proposal-b-sell"]),
        _proposal({
            **common,
            "proposal_id": "proposal-c-sell", "mandate_id": "sandbox-mandate-c",
            "principal_id": "agent-c-principal", "agent_id": "agent-c",
            "side": "SELL", "quantity": Decimal("80"),
            "bid_or_ask_price": Decimal("98.7"), "reliability": Decimal("0.55"),
            "failure_cost_per_unit": Decimal("2"),
        }, salts["proposal-c-sell"]),
    )
    return FinalistScenario(
        scenario="finalist", seed=seed, round_id=round_id,
        mandates=mandates, proposals=proposals, proposal_salts=salts,
        market=MarketContext(
            asset="BTC", external_buy_price="102", external_sell_price="98",
            external_fee_per_unit="0.05", external_slippage_per_unit="0.05",
            as_of=as_of,
        ),
        config=MechanismConfig(
            mechanism_version="strategic-sandbox-v1", price_tick="0.01",
            failure_penalty_weight="2", external_exposure_penalty_weight="1",
            tie_break_version="commitment-lexicographic-v1",
            maximum_selected_buyers=1, maximum_selected_sellers=1,
        ),
    )


def _selected_seller(result, proposals: tuple[AgentProposal, ...]) -> str | None:
    if not result.allocation_lines:
        return None
    seller_id = result.allocation_lines[0].seller_proposal_id
    return next(item.principal_id for item in proposals if item.proposal_id == seller_id)


def format_percentage(value: Decimal) -> str:
    return f"{(value * Decimal('100')).quantize(Decimal('0.1'))}%"


def run_finalist_demo(*, scenario: str = "finalist", seed: int = 17) -> dict:
    if scenario != "finalist":
        raise ValueError("unsupported strategic scenario")
    fixture = finalist_scenario(seed)
    arguments = {
        "round_id": fixture.round_id,
        "mandates": fixture.mandates,
        "proposals": fixture.proposals,
        "proposal_salts": fixture.proposal_salts,
        "market": fixture.market,
        "config": fixture.config,
    }
    baseline = allocate_price_only_baseline(**arguments)
    governed = allocate_governed_strategic(**arguments)
    baseline_seller = _selected_seller(baseline, fixture.proposals)
    governed_seller = _selected_seller(governed, fixture.proposals)
    return {
        "scenario": fixture.scenario,
        "round_id": fixture.round_id,
        "seed": fixture.seed,
        "security_level": "SIMULATION_ONLY",
        "baseline": baseline.public_dict(),
        "governed": governed.public_dict(),
        "comparison": {
            "baseline_selected_seller": baseline_seller,
            "governed_selected_seller": governed_seller,
            "baseline_risk_adjusted_surplus": decimal_text(
                baseline.risk_adjusted_surplus
            ),
            "governed_risk_adjusted_surplus": decimal_text(
                governed.risk_adjusted_surplus
            ),
            "governed_internal_match": decimal_text(governed.internal_match),
            "governed_residual_buy": decimal_text(governed.residual_buy),
            "external_quantity_avoided": decimal_text(
                governed.external_quantity_avoided
            ),
            "external_flow_reduction": format_percentage(
                governed.external_flow_reduction
            ),
            "decision_explanation": (
                "The price-only baseline selects Seller C's lower ask. The governed "
                "allocator selects Seller B because its lower expected failure cost "
                "produces higher risk-adjusted declared surplus under the same input digest."
            ),
        },
        "commitments": {
            "scheme": PROPOSAL_COMMITMENT_SCHEME,
            "values": {
                item.proposal_id: item.proposal_commitment
                for item in sorted(fixture.proposals, key=lambda item: item.proposal_id)
            },
            "notice": "APPLICATION-LAYER COMMITMENT; NOT A ZERO-KNOWLEDGE PROOF",
        },
        "disclosure": list(governed.disclosure),
        "cleanup": "not_required",
    }
