"""Fixed, deterministic inputs and disclosures for the P2-B1 CLI demo."""

from __future__ import annotations

from decimal import Decimal

from .fixtures import finalist_scenario
from .models import decimal_text
from .protocol import (
    MANDATE_DIGEST_NOTICE,
    DelegationMandateV1,
    IntentReservationRequest,
    mandate_digest,
)
from .resource_ledger import (
    InMemoryResourceLedger,
    LedgerConflictError,
    NonceReplayError,
)
from .safety import allocate_governed_with_resource_safety


SAFETY_DISCLOSURES = (
    "SIMULATION ONLY",
    "IN-MEMORY RESOURCE LEDGER",
    MANDATE_DIGEST_NOTICE,
    "NOT HUMAN-SIGNED AUTHORIZATION",
    "NOT POLICY ZK",
    "NOT PRIVATE MATCHING",
    "NO REAL FUNDS",
    "NO REAL SETTLEMENT",
)


def _selected_seller(result, proposals) -> str | None:
    if not result.allocation_lines:
        return None
    seller_id = result.allocation_lines[0].seller_proposal_id
    return next(item.principal_id for item in proposals if item.proposal_id == seller_id)


def finalist_delegation_mandates(seed: int = 17) -> tuple[DelegationMandateV1, ...]:
    fixture = finalist_scenario(seed)
    limits = {
        "sandbox-mandate-a": ("101", "20", "80"),
        "sandbox-mandate-b": ("99", "0", "80"),
        "sandbox-mandate-c": ("98.7", "0", "80"),
    }
    return tuple(
        DelegationMandateV1(
            mandate_id=item.mandate_id,
            principal_id=item.principal_id,
            authorized_agent_id=item.agent_id,
            market_id="fixture-btc-usdt",
            settlement_domain="innovatex-finalist-fixture",
            asset=item.asset,
            side=item.side,
            max_total_quantity=item.maximum_quantity,
            limit_price=limits[item.mandate_id][0],
            max_external_quantity=limits[item.mandate_id][1],
            min_fill_quantity=limits[item.mandate_id][2],
            fill_policy="ALLOW_PARTIAL",
            valid_from=1_700_000_000,
            expires_at=item.valid_until,
            mandate_nonce=f"mandate-nonce-{item.agent_id}-17",
        )
        for item in fixture.mandates
    )


def run_resource_safe_finalist(seed: int = 17):
    fixture = finalist_scenario(seed)
    return fixture, allocate_governed_with_resource_safety(
        round_id=fixture.round_id,
        mandates=finalist_delegation_mandates(seed),
        sandbox_mandates=fixture.mandates,
        proposals=fixture.proposals,
        proposal_salts=fixture.proposal_salts,
        market=fixture.market,
        config=fixture.config,
        now=fixture.market.as_of,
        reservation_ids={
            item.proposal_id: f"reservation-{item.proposal_id}" for item in fixture.proposals
        },
        proposal_nonces={
            item.proposal_id: f"proposal-nonce-{item.proposal_id}" for item in fixture.proposals
        },
        round_nonces={
            item.proposal_id: f"round-nonce-{item.proposal_id}" for item in fixture.proposals
        },
    )


def _safety_probe() -> dict:
    mandate = DelegationMandateV1(
        mandate_id="concurrency-probe-mandate",
        principal_id="probe-principal",
        authorized_agent_id="probe-agent",
        market_id="fixture-btc-usdt",
        settlement_domain="innovatex-finalist-fixture",
        asset="BTC",
        side="BUY",
        max_total_quantity="100",
        limit_price="101",
        max_external_quantity="100",
        min_fill_quantity="1",
        fill_policy="ALLOW_PARTIAL",
        valid_from=1_700_000_000,
        expires_at=2_000_000_000,
        mandate_nonce="concurrency-probe-mandate-nonce",
    )
    ledger = InMemoryResourceLedger()
    ledger.register_mandate(mandate)

    def request(
        reservation_id: str,
        proposal_id: str,
        round_id: str,
        proposal_nonce: str,
        round_nonce: str,
        expected_version: int,
    ) -> IntentReservationRequest:
        return IntentReservationRequest(
            reservation_id=reservation_id,
            mandate_id=mandate.mandate_id,
            proposal_id=proposal_id,
            round_id=round_id,
            principal_id=mandate.principal_id,
            agent_id=mandate.authorized_agent_id,
            asset=mandate.asset,
            side=mandate.side,
            quantity="80",
            proposal_nonce=proposal_nonce,
            round_nonce=round_nonce,
            expires_at=1_900_000_000,
            expected_ledger_version=expected_version,
        )

    first = request("probe-reservation-x", "probe-x", "probe-round-x", "proposal-nonce-x", "round-nonce-x", 0)
    second = request("probe-reservation-y", "probe-y", "probe-round-y", "proposal-nonce-y", "round-nonce-y", 0)
    ledger.reserve(first, now=1_800_000_000)
    second_rejected = False
    try:
        ledger.reserve(second, now=1_800_000_000)
    except LedgerConflictError:
        second_rejected = True
    after_competition = ledger.snapshot(mandate.mandate_id)
    ledger.release("probe-reservation-x", expected_version=after_competition.version)
    stable_version = ledger.snapshot(mandate.mandate_id).version

    proposal_replay_rejected = False
    try:
        ledger.reserve(
            request("probe-proposal-replay", "probe-z", "probe-round-z", "proposal-nonce-x", "round-nonce-z", stable_version),
            now=1_800_000_000,
        )
    except NonceReplayError:
        proposal_replay_rejected = True

    round_replay_rejected = False
    try:
        ledger.reserve(
            request("probe-round-replay", "probe-w", "probe-round-x", "proposal-nonce-w", "round-nonce-x", stable_version),
            now=1_800_000_000,
        )
    except NonceReplayError:
        round_replay_rejected = True

    stale_cas_rejected = False
    try:
        ledger.reserve(
            request("probe-stale", "probe-stale", "probe-round-stale", "proposal-nonce-stale", "round-nonce-stale", 1),
            now=1_800_000_000,
        )
    except LedgerConflictError:
        stale_cas_rejected = True
    final = ledger.snapshot(mandate.mandate_id)
    return {
        "authorized_quantity": decimal_text(after_competition.total_authorized),
        "first_reservation": "accepted",
        "second_concurrent_reservation": "rejected" if second_rejected else "accepted",
        "second_rejection_reason": LedgerConflictError.code if second_rejected else None,
        "oversubscription_prevented": (
            second_rejected
            and after_competition.reserved == Decimal("80")
            and after_competition.available == Decimal("20")
        ),
        "proposal_replay_rejected": proposal_replay_rejected,
        "round_replay_rejected": round_replay_rejected,
        "stale_cas_rejected": stale_cas_rejected,
        "ledger_invariant_holds": after_competition.invariant_holds and final.invariant_holds,
    }


def run_finalist_safety_demo(*, scenario: str = "finalist", seed: int = 17) -> dict:
    if scenario != "finalist":
        raise ValueError("unsupported strategic safety scenario")
    fixture, safe = run_resource_safe_finalist(seed)
    allocation = safe.allocation
    buyer = next(item for item in safe.reservations if item.proposal_id == "proposal-a-buy")
    mandates = finalist_delegation_mandates(seed)
    return {
        "scenario": scenario,
        "seed": seed,
        "security_level": "SIMULATION_ONLY_IN_MEMORY_RESOURCE_LEDGER",
        "mandate_schema": "DelegationMandateV1",
        "mandate_digests": {
            item.mandate_id: mandate_digest(item) for item in mandates
        },
        "resource_safety": _safety_probe(),
        "allocation": {
            "governed_selected_seller": _selected_seller(allocation, fixture.proposals),
            "internal_match": decimal_text(allocation.internal_match),
            "residual_buy_reserved": decimal_text(buyer.reserved_quantity),
            "settlement_status": "NOT_EXECUTED",
        },
        "disclosures": list(SAFETY_DISCLOSURES),
        "cleanup": "not_required",
    }
