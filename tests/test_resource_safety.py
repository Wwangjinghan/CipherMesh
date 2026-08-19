from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from pydantic import ValidationError

from src.cli import main as cli_main
from src.strategic_coordination.fixtures import finalist_scenario, format_percentage
from src.strategic_coordination.protocol import (
    MANDATE_DIGEST_DOMAIN,
    DelegationMandateV1,
    IntentReservationRequest,
    canonical_mandate_bytes,
    mandate_digest,
)
from src.strategic_coordination.resource_ledger import (
    InMemoryResourceLedger,
    InsufficientAvailableQuantity,
    InvalidLedgerTransition,
    LedgerConflictError,
    LedgerError,
    NonceReplayError,
    ReservationConflictError,
    ReservationState,
)
from src.strategic_coordination.safety_fixtures import (
    finalist_delegation_mandates,
    run_finalist_safety_demo,
    run_resource_safe_finalist,
)
from src.strategic_coordination.safety import allocate_governed_with_resource_safety


NOW = 1_800_000_000


def _mandate(**changes) -> DelegationMandateV1:
    values = {
        "mandate_id": "mandate-1",
        "principal_id": "principal-1",
        "authorized_agent_id": "agent-1",
        "market_id": "btc-usdt-fixture",
        "settlement_domain": "fixture-domain",
        "asset": "BTC",
        "side": "BUY",
        "max_total_quantity": "100",
        "limit_price": "101.25",
        "max_external_quantity": "20",
        "min_fill_quantity": "1",
        "fill_policy": "ALLOW_PARTIAL",
        "valid_from": 1_700_000_000,
        "expires_at": 2_000_000_000,
        "mandate_nonce": "mandate-nonce-1",
    }
    values.update(changes)
    return DelegationMandateV1(**values)


def _request(mandate: DelegationMandateV1, **changes) -> IntentReservationRequest:
    values = {
        "reservation_id": "reservation-1",
        "mandate_id": mandate.mandate_id,
        "proposal_id": "proposal-1",
        "round_id": "round-1",
        "principal_id": mandate.principal_id,
        "agent_id": mandate.authorized_agent_id,
        "asset": mandate.asset,
        "side": mandate.side,
        "quantity": "80",
        "proposal_nonce": "proposal-nonce-1",
        "round_nonce": "round-nonce-1",
        "expires_at": 1_900_000_000,
        "expected_ledger_version": 0,
    }
    values.update(changes)
    return IntentReservationRequest(**values)


def _registered(mandate: DelegationMandateV1 | None = None):
    mandate = mandate or _mandate()
    ledger = InMemoryResourceLedger()
    ledger.register_mandate(mandate)
    return mandate, ledger


def test_mandate_canonical_bytes_and_digest_are_deterministic():
    mandate = _mandate()
    assert canonical_mandate_bytes(mandate) == canonical_mandate_bytes(mandate)
    assert mandate_digest(mandate) == mandate_digest(mandate)
    assert MANDATE_DIGEST_DOMAIN == "CIPHERMESH_DELEGATION_MANDATE_V1"


def test_mandate_input_field_order_does_not_change_canonical_result():
    raw = _mandate().model_dump(mode="python")
    reordered = {key: raw[key] for key in reversed(tuple(raw))}
    assert canonical_mandate_bytes(raw) == canonical_mandate_bytes(reordered)
    assert mandate_digest(raw) == mandate_digest(reordered)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_total_quantity", "101"),
        ("limit_price", "101.26"),
        ("authorized_agent_id", "agent-2"),
        ("principal_id", "principal-2"),
        ("asset", "ETH"),
        ("side", "SELL"),
        ("expires_at", 2_000_000_001),
        ("mandate_nonce", "mandate-nonce-2"),
    ],
)
def test_mandate_digest_binds_critical_fields(field, value):
    original = _mandate()
    changed = original.model_dump(mode="python")
    changed[field] = value
    assert mandate_digest(original) != mandate_digest(changed)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_total_quantity", 100.0),
        ("limit_price", 101.25),
        ("max_external_quantity", 20.0),
        ("min_fill_quantity", 1.0),
    ],
)
def test_mandate_rejects_binary_float(field, value):
    raw = _mandate().model_dump(mode="python")
    raw[field] = value
    with pytest.raises(ValidationError, match="binary float"):
        DelegationMandateV1.model_validate(raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"max_total_quantity": "0"},
        {"limit_price": "0"},
        {"valid_from": 2_000_000_000},
        {"min_fill_quantity": "101"},
        {"max_external_quantity": "101"},
        {"fill_policy": "UNKNOWN"},
        {"fill_policy": "FILL_OR_KILL", "min_fill_quantity": "80"},
        {"mandate_id": "bad id with spaces"},
    ],
)
def test_invalid_mandate_boundaries_fail_closed(changes):
    with pytest.raises(ValidationError):
        _mandate(**changes)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("principal_id", "other-principal", "PRINCIPAL_MISMATCH"),
        ("agent_id", "other-agent", "AGENT_MISMATCH"),
        ("asset", "ETH", "ASSET_MISMATCH"),
        ("side", "SELL", "SIDE_MISMATCH"),
    ],
)
def test_reservation_identity_must_match_mandate(field, value, message):
    mandate, ledger = _registered()
    with pytest.raises(LedgerError, match=message):
        ledger.reserve(_request(mandate, **{field: value}), now=NOW)
    assert ledger.snapshot(mandate.mandate_id).version == 0


def test_register_initializes_total_and_available_and_rejects_duplicate():
    mandate, ledger = _registered()
    snapshot = ledger.snapshot(mandate.mandate_id)
    assert snapshot.total_authorized == Decimal("100")
    assert snapshot.available == Decimal("100")
    assert snapshot.reserved == snapshot.allocated == snapshot.consumed == Decimal("0")
    assert snapshot.invariant_holds
    with pytest.raises(ReservationConflictError, match="DUPLICATE_MANDATE_ID"):
        ledger.register_mandate(mandate)


def test_reserve_moves_available_to_reserved_and_preserves_invariant():
    mandate, ledger = _registered()
    reserved = ledger.reserve(_request(mandate), now=NOW)
    snapshot = ledger.snapshot(mandate.mandate_id)
    assert reserved.state == ReservationState.RESERVED
    assert (snapshot.available, snapshot.reserved) == (Decimal("20"), Decimal("80"))
    assert snapshot.version == 1
    assert snapshot.invariant_holds


def test_allocate_is_pending_not_consumed():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    allocated = ledger.allocate("reservation-1", "60", expected_version=1, external_residual_pending=True)
    snapshot = ledger.snapshot(mandate.mandate_id)
    assert allocated.state == ReservationState.ALLOCATED_PENDING_SETTLEMENT
    assert allocated.reserved_quantity == Decimal("20")
    assert allocated.allocated_quantity == Decimal("60")
    assert snapshot.allocated == Decimal("60")
    assert snapshot.consumed == Decimal("0")
    assert snapshot.invariant_holds


def test_release_restores_available_without_increasing_authorized_total():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    released = ledger.release("reservation-1", expected_version=1)
    snapshot = ledger.snapshot(mandate.mandate_id)
    assert released.state == ReservationState.RELEASED
    assert snapshot.available == snapshot.total_authorized == Decimal("100")
    assert snapshot.reserved == Decimal("0")


def test_consume_only_moves_fully_allocated_quantity_to_consumed():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    ledger.allocate("reservation-1", "80", expected_version=1)
    consumed = ledger.consume("reservation-1", "80", expected_version=2)
    snapshot = ledger.snapshot(mandate.mandate_id)
    assert consumed.state == ReservationState.CONSUMED
    assert snapshot.consumed == Decimal("80")
    assert snapshot.available == Decimal("20")
    assert snapshot.invariant_holds


def test_terminal_reservation_cannot_be_reactivated():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    ledger.release("reservation-1", expected_version=1)
    with pytest.raises(InvalidLedgerTransition):
        ledger.allocate("reservation-1", "1", expected_version=2)
    assert ledger.snapshot(mandate.mandate_id).version == 2


def test_expire_uses_explicit_time_and_restores_available():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    with pytest.raises(InvalidLedgerTransition, match="has not expired"):
        ledger.expire("reservation-1", now=1_899_999_999, expected_version=1)
    expired = ledger.expire("reservation-1", now=1_900_000_000, expected_version=1)
    assert expired.state == ReservationState.EXPIRED
    assert ledger.snapshot(mandate.mandate_id).available == Decimal("100")


def test_correct_cas_succeeds_and_stale_cas_is_side_effect_free():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    before = ledger.snapshot(mandate.mandate_id)
    with pytest.raises(LedgerConflictError):
        ledger.allocate("reservation-1", "10", expected_version=0)
    assert ledger.snapshot(mandate.mandate_id) == before


def test_cas_failure_does_not_consume_nonce():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    ledger.release("reservation-1", expected_version=1)
    stale = _request(
        mandate,
        reservation_id="reservation-stale",
        proposal_id="proposal-stale",
        round_id="round-stale",
        proposal_nonce="nonce-not-consumed",
        round_nonce="round-nonce-not-consumed",
        expected_ledger_version=1,
    )
    before = ledger.snapshot(mandate.mandate_id)
    with pytest.raises(LedgerConflictError):
        ledger.reserve(stale, now=NOW)
    assert ledger.snapshot(mandate.mandate_id) == before
    retry = stale.model_copy(update={
        "reservation_id": "reservation-retry",
        "expected_ledger_version": 2,
    })
    assert ledger.reserve(retry, now=NOW).state == ReservationState.RESERVED


def test_proposal_nonce_replay_is_rejected_without_mutation():
    mandate, ledger = _registered()
    first = _request(mandate)
    ledger.reserve(first, now=NOW)
    ledger.release(first.reservation_id, expected_version=1)
    replay = _request(
        mandate,
        reservation_id="reservation-2",
        proposal_id="proposal-2",
        round_id="round-2",
        round_nonce="round-nonce-2",
        expected_ledger_version=2,
    )
    before = ledger.snapshot(mandate.mandate_id)
    with pytest.raises(NonceReplayError, match="PROPOSAL_NONCE_REPLAY"):
        ledger.reserve(replay, now=NOW)
    assert ledger.snapshot(mandate.mandate_id) == before


def test_round_nonce_replay_is_rejected_without_mutation():
    mandate, ledger = _registered()
    first = _request(mandate)
    ledger.reserve(first, now=NOW)
    ledger.release(first.reservation_id, expected_version=1)
    replay = _request(
        mandate,
        reservation_id="reservation-2",
        proposal_id="proposal-2",
        proposal_nonce="proposal-nonce-2",
        expected_ledger_version=2,
    )
    before = ledger.snapshot(mandate.mandate_id)
    with pytest.raises(NonceReplayError, match="ROUND_NONCE_REPLAY"):
        ledger.reserve(replay, now=NOW)
    assert ledger.snapshot(mandate.mandate_id) == before


def test_failed_reservation_does_not_consume_nonce():
    mandate, ledger = _registered()
    too_large = _request(mandate, quantity="101")
    with pytest.raises(InsufficientAvailableQuantity):
        ledger.reserve(too_large, now=NOW)
    valid = _request(mandate, reservation_id="reservation-2", quantity="80")
    assert ledger.reserve(valid, now=NOW).state == ReservationState.RESERVED


def test_second_active_proposal_in_same_round_is_rejected():
    mandate, ledger = _registered()
    ledger.reserve(_request(mandate), now=NOW)
    second = _request(
        mandate,
        reservation_id="reservation-2",
        proposal_id="proposal-2",
        proposal_nonce="proposal-nonce-2",
        round_nonce="round-nonce-2",
        quantity="10",
        expected_ledger_version=1,
    )
    with pytest.raises(LedgerError, match="ACTIVE_PROPOSAL_ALREADY_EXISTS_FOR_ROUND"):
        ledger.reserve(second, now=NOW)


def test_identical_reservation_retry_is_idempotent():
    mandate, ledger = _registered()
    request = _request(mandate)
    first = ledger.reserve(request, now=NOW)
    before = ledger.snapshot(mandate.mandate_id)
    second = ledger.reserve(request, now=NOW)
    assert second == first
    assert ledger.snapshot(mandate.mandate_id) == before


def test_same_reservation_id_with_different_payload_fails_closed():
    mandate, ledger = _registered()
    request = _request(mandate)
    ledger.reserve(request, now=NOW)
    before = ledger.snapshot(mandate.mandate_id)
    with pytest.raises(ReservationConflictError):
        ledger.reserve(request.model_copy(update={"quantity": Decimal("79")}), now=NOW)
    assert ledger.snapshot(mandate.mandate_id) == before


def test_concurrent_80_plus_80_allows_exactly_one_without_sleep():
    mandate, ledger = _registered()
    barrier = Barrier(3)
    requests = (
        _request(mandate, reservation_id="reservation-x", proposal_id="proposal-x",
                 round_id="round-x", proposal_nonce="proposal-nonce-x",
                 round_nonce="round-nonce-x"),
        _request(mandate, reservation_id="reservation-y", proposal_id="proposal-y",
                 round_id="round-y", proposal_nonce="proposal-nonce-y",
                 round_nonce="round-nonce-y"),
    )

    def attempt(request):
        barrier.wait()
        try:
            ledger.reserve(request, now=NOW)
            return "accepted"
        except (LedgerConflictError, InsufficientAvailableQuantity):
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt, request) for request in requests]
        barrier.wait()
        outcomes = [future.result() for future in futures]
    snapshot = ledger.snapshot(mandate.mandate_id)
    assert outcomes.count("accepted") == 1
    assert outcomes.count("rejected") == 1
    assert snapshot.reserved == Decimal("80")
    assert snapshot.available == Decimal("20")
    assert snapshot.invariant_holds


def test_p2a_results_remain_unchanged_through_safety_adapter():
    fixture, safe = run_resource_safe_finalist()
    allocation = safe.allocation
    assert allocation.allocation_lines[0].seller_proposal_id == "proposal-b-sell"
    assert allocation.internal_match == Decimal("80")
    assert allocation.residual_buy == Decimal("20")
    assert format_percentage(allocation.external_flow_reduction) == "88.9%"
    baseline = finalist_scenario()
    assert fixture == baseline


def test_adapter_rejects_proposal_mandate_identity_mismatch_before_allocation():
    fixture = finalist_scenario()
    mandates = list(finalist_delegation_mandates())
    raw = mandates[0].model_dump(mode="python")
    raw["principal_id"] = "different-principal"
    mandates[0] = DelegationMandateV1.model_validate(raw)
    proposal_ids = {item.proposal_id for item in fixture.proposals}
    with pytest.raises(ValueError, match="PRINCIPAL_MISMATCH"):
        allocate_governed_with_resource_safety(
            round_id=fixture.round_id,
            mandates=mandates,
            sandbox_mandates=fixture.mandates,
            proposals=fixture.proposals,
            proposal_salts=fixture.proposal_salts,
            market=fixture.market,
            config=fixture.config,
            now=fixture.market.as_of,
            reservation_ids={item: f"reservation-{item}" for item in proposal_ids},
            proposal_nonces={item: f"proposal-nonce-{item}" for item in proposal_ids},
            round_nonces={item: f"round-nonce-{item}" for item in proposal_ids},
        )


def test_safety_adapter_is_input_order_independent():
    fixture = finalist_scenario()
    mandates = finalist_delegation_mandates()
    proposal_ids = {item.proposal_id for item in fixture.proposals}
    common = {
        "round_id": fixture.round_id,
        "proposal_salts": fixture.proposal_salts,
        "market": fixture.market,
        "config": fixture.config,
        "now": fixture.market.as_of,
        "reservation_ids": {item: f"reservation-{item}" for item in proposal_ids},
        "proposal_nonces": {item: f"proposal-nonce-{item}" for item in proposal_ids},
        "round_nonces": {item: f"round-nonce-{item}" for item in proposal_ids},
    }
    original = allocate_governed_with_resource_safety(
        mandates=mandates,
        sandbox_mandates=fixture.mandates,
        proposals=fixture.proposals,
        **common,
    )
    reversed_result = allocate_governed_with_resource_safety(
        mandates=tuple(reversed(mandates)),
        sandbox_mandates=tuple(reversed(fixture.mandates)),
        proposals=tuple(reversed(fixture.proposals)),
        **common,
    )
    assert reversed_result.allocation.result_digest == original.allocation.result_digest
    assert reversed_result.snapshots == original.snapshots


def test_selected_and_unselected_resource_states_are_explicit():
    _, safe = run_resource_safe_finalist()
    reservations = {item.proposal_id: item for item in safe.reservations}
    buyer = reservations["proposal-a-buy"]
    assert buyer.state == ReservationState.ALLOCATED_PENDING_SETTLEMENT
    assert (buyer.allocated_quantity, buyer.reserved_quantity) == (Decimal("80"), Decimal("20"))
    assert buyer.external_residual_pending
    assert reservations["proposal-b-sell"].allocated_quantity == Decimal("80")
    assert reservations["proposal-c-sell"].state == ReservationState.RELEASED
    assert all(item.invariant_holds for item in safe.snapshots)


def test_p2a_baseline_is_still_seller_c_and_reduction_is_flow_not_profit():
    body = run_finalist_safety_demo()
    original = finalist_scenario()
    from src.strategic_coordination.mechanism import allocate_price_only_baseline

    baseline = allocate_price_only_baseline(
        round_id=original.round_id,
        mandates=original.mandates,
        proposals=tuple(reversed(original.proposals)),
        proposal_salts=original.proposal_salts,
        market=original.market,
        config=original.config,
    )
    assert baseline.allocation_lines[0].seller_proposal_id == "proposal-c-sell"
    assert body["allocation"]["governed_selected_seller"] == "agent-b-principal"
    assert body["allocation"]["settlement_status"] == "NOT_EXECUTED"
    assert "profit" not in json.dumps(body).lower()


def test_safety_cli_is_deterministic_and_fully_disclosed(capsys):
    assert cli_main(["strategic-safety-demo", "--scenario", "finalist", "--seed", "17"]) == 0
    first = capsys.readouterr().out
    assert cli_main(["strategic-safety-demo", "--scenario", "finalist", "--seed", "17"]) == 0
    second = capsys.readouterr().out
    assert first == second
    body = json.loads(first)
    assert body["resource_safety"]["oversubscription_prevented"] is True
    assert body["resource_safety"]["proposal_replay_rejected"] is True
    assert body["resource_safety"]["round_replay_rejected"] is True
    assert body["resource_safety"]["stale_cas_rejected"] is True
    assert "APPLICATION-LAYER MANDATE DIGEST" in body["disclosures"]
    assert "NOT HUMAN-SIGNED AUTHORIZATION" in body["disclosures"]
    assert "NO REAL SETTLEMENT" in body["disclosures"]


def test_fixture_mandates_use_unique_ids_and_deterministic_digests():
    mandates = finalist_delegation_mandates()
    assert len({item.mandate_id for item in mandates}) == len(mandates)
    assert [mandate_digest(item) for item in mandates] == [mandate_digest(item) for item in mandates]
