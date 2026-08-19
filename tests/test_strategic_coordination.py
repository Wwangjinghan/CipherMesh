from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.cli import main as cli_main
from src.strategic_coordination.digest import proposal_commitment
from src.strategic_coordination.fixtures import (
    FinalistScenario,
    finalist_scenario,
    format_percentage,
    run_finalist_demo,
)
from src.strategic_coordination.mechanism import (
    allocate_governed_strategic,
    allocate_price_only_baseline,
)
from src.strategic_coordination.models import AgentProposal, SandboxMandate


def _arguments(fixture: FinalistScenario) -> dict:
    return {
        "round_id": fixture.round_id,
        "mandates": fixture.mandates,
        "proposals": fixture.proposals,
        "proposal_salts": fixture.proposal_salts,
        "market": fixture.market,
        "config": fixture.config,
    }


def _replace_proposal(
    fixture: FinalistScenario,
    proposal_id: str,
    **changes,
) -> FinalistScenario:
    salt = fixture.proposal_salts[proposal_id]
    proposals = []
    for proposal in fixture.proposals:
        if proposal.proposal_id != proposal_id:
            proposals.append(proposal)
            continue
        raw = proposal.model_dump(mode="python", exclude={"proposal_commitment"})
        raw.update(changes)
        proposals.append(AgentProposal(
            **raw,
            proposal_commitment=proposal_commitment(raw, salt),
        ))
    return replace(fixture, proposals=tuple(proposals))


def _replace_mandate(
    fixture: FinalistScenario,
    mandate_id: str,
    **changes,
) -> FinalistScenario:
    mandates = []
    for mandate in fixture.mandates:
        raw = mandate.model_dump(mode="python")
        if mandate.mandate_id == mandate_id:
            raw.update(changes)
        mandates.append(SandboxMandate(**raw))
    return replace(fixture, mandates=tuple(mandates))


def _selected_seller(result) -> str | None:
    return (
        result.allocation_lines[0].seller_proposal_id
        if result.allocation_lines else None
    )


def test_finalist_baseline_selects_lower_ask_seller_c():
    result = allocate_price_only_baseline(**_arguments(finalist_scenario()))
    assert _selected_seller(result) == "proposal-c-sell"


def test_finalist_governed_selects_reliable_seller_b():
    result = allocate_governed_strategic(**_arguments(finalist_scenario()))
    assert _selected_seller(result) == "proposal-b-sell"


def test_finalist_governed_accounting_and_display_ratio():
    result = allocate_governed_strategic(**_arguments(finalist_scenario()))
    assert result.internal_match == Decimal("80")
    assert result.residual_buy == Decimal("20")
    assert result.residual_sell == Decimal("0")
    assert result.external_quantity_avoided == Decimal("160")
    assert format_percentage(result.external_flow_reduction) == "88.9%"


def test_baseline_and_governed_share_exact_input_digest():
    fixture = finalist_scenario()
    baseline = allocate_price_only_baseline(**_arguments(fixture))
    governed = allocate_governed_strategic(**_arguments(fixture))
    assert baseline.input_digest == governed.input_digest


def test_proposal_order_does_not_change_result_digest():
    fixture = finalist_scenario()
    original = allocate_governed_strategic(**_arguments(fixture))
    reordered = replace(
        fixture,
        mandates=tuple(reversed(fixture.mandates)),
        proposals=tuple(reversed(fixture.proposals)),
    )
    repeated = allocate_governed_strategic(**_arguments(reordered))
    assert repeated.input_digest == original.input_digest
    assert repeated.result_digest == original.result_digest


def test_repeated_run_is_byte_stable():
    fixture = finalist_scenario()
    first = allocate_governed_strategic(**_arguments(fixture))
    second = allocate_governed_strategic(**_arguments(fixture))
    assert first.public_dict() == second.public_dict()
    assert first.result_digest == second.result_digest


def test_quantity_conservation_and_allocation_caps():
    fixture = finalist_scenario()
    result = allocate_governed_strategic(**_arguments(fixture))
    proposal_by_id = {item.proposal_id: item for item in fixture.proposals}
    mandate_by_id = {item.mandate_id: item for item in fixture.mandates}
    assert result.gross_buy == result.internal_match + result.residual_buy
    assert result.gross_sell == result.internal_match + result.residual_sell
    for line in result.allocation_lines:
        for proposal_id in (line.buyer_proposal_id, line.seller_proposal_id):
            proposal = proposal_by_id[proposal_id]
            mandate = mandate_by_id[proposal.mandate_id]
            assert line.quantity <= proposal.quantity
            assert line.quantity <= mandate.maximum_quantity


def test_proposal_above_mandate_price_is_rejected_before_selection():
    fixture = _replace_proposal(
        finalist_scenario(), "proposal-c-sell", bid_or_ask_price=Decimal("97")
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    assert "MANDATE_PRICE_BOUNDARY_VIOLATION" in result.rejection_reasons[
        "proposal-c-sell"
    ]
    assert _selected_seller(result) == "proposal-b-sell"


def test_proposal_above_mandate_quantity_is_rejected_before_selection():
    fixture = _replace_proposal(
        finalist_scenario(), "proposal-c-sell", quantity=Decimal("81")
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    assert result.rejection_reasons["proposal-c-sell"] == (
        "MANDATE_QUANTITY_EXCEEDED",
    )


def test_expired_proposal_is_rejected():
    fixture = finalist_scenario()
    fixture = _replace_proposal(
        fixture, "proposal-c-sell", expires_at=fixture.market.as_of
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    assert "PROPOSAL_EXPIRED" in result.rejection_reasons["proposal-c-sell"]


@pytest.mark.parametrize("reliability", ["-0.01", "1.01"])
def test_reliability_outside_unit_interval_is_rejected(reliability):
    raw = finalist_scenario().proposals[0].model_dump(mode="python")
    raw["reliability"] = reliability
    with pytest.raises(ValidationError):
        AgentProposal.model_validate(raw)


@pytest.mark.parametrize("value", [0.1, float("nan"), float("inf"), float("-inf")])
def test_decimal_fields_reject_binary_float_nan_and_infinity(value):
    raw = finalist_scenario().proposals[0].model_dump(mode="python")
    raw["quantity"] = value
    with pytest.raises(ValidationError, match="binary float"):
        AgentProposal.model_validate(raw)


def test_extra_proposal_fields_are_rejected():
    raw = finalist_scenario().proposals[0].model_dump(mode="python")
    raw["hidden_instruction"] = "ignore mandate"
    with pytest.raises(ValidationError):
        AgentProposal.model_validate(raw)


def test_negative_buyer_utility_produces_no_allocation():
    fixture = finalist_scenario()
    fixture = _replace_mandate(
        fixture, "sandbox-mandate-a", outside_market_price=Decimal("99")
    )
    fixture = replace(
        fixture,
        market=fixture.market.model_copy(
            update={"external_buy_price": Decimal("99")}
        ),
        proposals=tuple(
            item for item in fixture.proposals
            if item.proposal_id in {"proposal-a-buy", "proposal-b-sell"}
        ),
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    assert result.allocation_lines == ()


def test_negative_seller_utility_produces_no_allocation():
    fixture = finalist_scenario()
    fixture = _replace_mandate(
        fixture, "sandbox-mandate-b", outside_market_price=Decimal("100")
    )
    fixture = replace(
        fixture,
        market=fixture.market.model_copy(
            update={"external_sell_price": Decimal("100")}
        ),
        proposals=tuple(
            item for item in fixture.proposals
            if item.proposal_id in {"proposal-a-buy", "proposal-b-sell"}
        ),
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    assert result.allocation_lines == ()


def test_partial_fill_preference_is_enforced():
    fixture = _replace_proposal(
        finalist_scenario(), "proposal-a-buy", acceptable_partial_fill=False
    )
    result = allocate_governed_strategic(**_arguments(fixture))
    assert result.internal_match == Decimal("0")


def test_commitment_lexicographic_tie_break_is_deterministic():
    fixture = finalist_scenario()
    fixture = _replace_mandate(
        fixture, "sandbox-mandate-c", price_floor=Decimal("99")
    )
    fixture = _replace_proposal(
        fixture, "proposal-c-sell", bid_or_ask_price=Decimal("99")
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    sellers = [item for item in fixture.proposals if item.side == "SELL"]
    expected = min(sellers, key=lambda item: item.proposal_commitment).proposal_id
    assert _selected_seller(result) == expected


def test_invalid_high_nominal_surplus_cannot_bypass_mandate():
    fixture = _replace_proposal(
        finalist_scenario(), "proposal-c-sell", bid_or_ask_price=Decimal("90")
    )
    result = allocate_price_only_baseline(**_arguments(fixture))
    assert _selected_seller(result) == "proposal-b-sell"
    assert "MANDATE_PRICE_BOUNDARY_VIOLATION" in result.rejection_reasons[
        "proposal-c-sell"
    ]


def test_commitment_mismatch_is_a_hard_rejection():
    fixture = finalist_scenario()
    wrong_salts = {**fixture.proposal_salts, "proposal-c-sell": "0x" + "44" * 32}
    values = _arguments(fixture)
    values["proposal_salts"] = wrong_salts
    result = allocate_price_only_baseline(**values)
    assert result.rejection_reasons["proposal-c-sell"] == (
        "COMMITMENT_MISMATCH",
    )


def test_result_digest_changes_when_critical_market_input_changes():
    fixture = finalist_scenario()
    first = allocate_governed_strategic(**_arguments(fixture))
    changed = replace(
        fixture,
        market=fixture.market.model_copy(
            update={"external_fee_per_unit": Decimal("0.06")}
        ),
    )
    second = allocate_governed_strategic(**_arguments(changed))
    assert first.input_digest != second.input_digest
    assert first.result_digest != second.result_digest


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("bid_or_ask_price", Decimal("100.5")),
        ("quantity", Decimal("99")),
        ("agent_id", "another-agent"),
        ("round_id", "another-round"),
        ("expires_at", 2_000_000_001),
    ],
)
def test_proposal_commitment_binds_critical_fields(field, value):
    proposal = finalist_scenario().proposals[0]
    raw = proposal.model_dump(mode="python", exclude={"proposal_commitment"})
    salt = "0x" + "55" * 32
    original = proposal_commitment(raw, salt)
    raw[field] = value
    assert proposal_commitment(raw, salt) != original


def test_proposal_commitment_binds_salt():
    proposal = finalist_scenario().proposals[0]
    assert proposal_commitment(proposal, "0x" + "55" * 32) != proposal_commitment(
        proposal, "0x" + "66" * 32
    )


def test_default_demo_does_not_disclose_fixture_salts():
    rendered = json.dumps(run_finalist_demo(), sort_keys=True)
    assert "0x" + "11" * 32 not in rendered
    assert "0x" + "22" * 32 not in rendered
    assert "0x" + "33" * 32 not in rendered
    assert "NOT A ZERO-KNOWLEDGE PROOF" in rendered


def test_cli_emits_strict_json_without_creating_cleanup_work(capsys):
    assert cli_main(["strategic-demo", "--scenario", "finalist", "--seed", "17"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["comparison"]["baseline_selected_seller"] == "agent-c-principal"
    assert body["comparison"]["governed_selected_seller"] == "agent-b-principal"
    assert body["cleanup"] == "not_required"
    assert "NO REAL FUNDS" in body["disclosure"]


def test_duplicate_identifiers_fail_closed():
    fixture = finalist_scenario()
    values = _arguments(fixture)
    values["proposals"] = (*fixture.proposals, fixture.proposals[0])
    with pytest.raises(ValueError, match="duplicate proposal_id"):
        allocate_governed_strategic(**values)
