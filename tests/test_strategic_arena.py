from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.auth import require_operator
from src.strategic_arena_api import router
from src.strategic_coordination.arena import (
    AllocationMode,
    ExternalCondition,
    FillPolicy,
    StrategicArenaRequest,
    StrategicArenaResponse,
    build_strategic_arena,
)
from src.strategic_coordination.conditional_fixtures import signed_finalist_fixture
from src.strategic_coordination.signed_protocol import intent_envelope_digest


def _request(**changes) -> StrategicArenaRequest:
    return StrategicArenaRequest(**changes)


def test_finalist_arena_uses_authoritative_80_20_allocation_and_comparison():
    result = build_strategic_arena(_request())
    assert result.execution_scope == "DETERMINISTIC_SANDBOX"
    assert result.settlement_effect == "NONE"
    assert result.authoritative_for_funds is False
    assert result.comparison.price_only.selected_seller == "agent-c-principal"
    assert result.comparison.governed.selected_seller == "agent-b-principal"
    assert result.comparison.governed.internal_match == "80"
    assert result.comparison.governed.residual_buy == "20"
    assert result.comparison.governed.external_quantity_avoided == "160"
    assert result.comparison.governed.external_flow_reduction == "88.9%"
    assert result.comparison.governed.external_flow_reduction_formula == (
        "(100 + 80 - 20) / (100 + 80) = 160 / 180 = 88.9%"
    )
    assert result.comparison.price_only.result_digest != result.comparison.governed.result_digest


def test_arena_verifies_all_signed_authority_chains_without_exposing_keys():
    result = build_strategic_arena(_request())
    cards = [result.buyer, *result.sellers]
    assert len(cards) == 3
    assert all(item.mandate_signature_verified for item in cards)
    assert all(item.intent_signature_verified for item in cards)
    assert all(item.mandate_digest.startswith("0x") for item in cards)
    rendered = result.model_dump_json().lower()
    assert "private_key" not in rendered
    assert "mnemonic" not in rendered
    assert "0x" + "44" * 32 not in rendered


@pytest.mark.parametrize(
    ("policy", "state", "buyer_available", "buyer_allocated"),
    [
        (FillPolicy.PARTIAL_OK, "PARTIAL_INTERNAL_ONLY", "20", "80"),
        (FillPolicy.ALL_OR_NONE, "ABORTED_AND_RELEASED", "100", "0"),
    ],
)
def test_price_limit_failure_obeys_authoritative_fill_policy(
    policy, state, buyer_available, buyer_allocated,
):
    result = build_strategic_arena(_request(
        fill_policy=policy,
        external_condition=ExternalCondition.PRICE_LIMIT_BREACH,
    ))
    buyer = next(item for item in result.ledger if item.principal_id == "agent-a-principal")
    assert result.conditional.state == state
    assert result.conditional.failure_code == "PRICE_LIMIT_BREACH"
    assert buyer.after_available == buyer_available
    assert buyer.after_allocated == buyer_allocated
    assert buyer.after_consumed == "0"


def test_feasible_condition_is_ready_to_commit_but_never_settled():
    result = build_strategic_arena(_request(
        fill_policy=FillPolicy.ALL_OR_NONE,
        external_condition=ExternalCondition.FEASIBLE,
    ))
    assert result.conditional.state == "READY_TO_COMMIT"
    assert result.conditional.accepted
    assert not result.conditional.settlement_performed
    assert all(item.after_consumed == "0" for item in result.ledger)
    assert "READY_TO_COMMIT IS NOT SETTLED" in result.audit.disclosures


@pytest.mark.parametrize(
    ("condition", "authoritative_code"),
    [
        (ExternalCondition.STALE_ORACLE, "ORACLE_SNAPSHOT_STALE"),
        (ExternalCondition.EXCESSIVE_DRIFT, "ORACLE_PRICE_DRIFT_EXCEEDED"),
    ],
)
def test_oracle_failure_is_fail_closed_and_does_not_mutate_ledger(
    condition, authoritative_code,
):
    result = build_strategic_arena(_request(external_condition=condition))
    assert result.conditional.state == "PREFLIGHT_FAILED"
    assert result.conditional.failure_code == condition.value
    assert result.conditional.authoritative_error == authoritative_code
    assert result.conditional.plan_digest is None
    assert all(item.version == 0 for item in result.ledger)
    assert all(item.before_available == item.after_available for item in result.ledger)
    assert all(item.after_reserved == item.after_allocated == item.after_consumed == "0" for item in result.ledger)


def test_allocation_selector_changes_only_active_view_not_authoritative_results():
    price = build_strategic_arena(_request(allocation_mode=AllocationMode.PRICE_ONLY))
    governed = build_strategic_arena(_request(allocation_mode=AllocationMode.GOVERNED))
    assert price.comparison.active_mode == AllocationMode.PRICE_ONLY
    assert governed.comparison.active_mode == AllocationMode.GOVERNED
    assert price.comparison.price_only == governed.comparison.price_only
    assert price.comparison.governed == governed.comparison.governed


def test_arena_request_is_closed_and_rejects_invalid_seed_or_enum():
    with pytest.raises(ValidationError):
        StrategicArenaRequest(deterministic_seed=29)
    with pytest.raises(ValidationError):
        StrategicArenaRequest(external_condition="NETWORK_ROUTER")
    with pytest.raises(ValidationError):
        StrategicArenaRequest.model_validate({"unexpected": True})


def test_intent_envelope_digest_is_stable_and_binds_signed_message():
    fixture = signed_finalist_fixture()
    signed = fixture.participants[0].signed_intent
    first = intent_envelope_digest(signed.intent, signed.domain)
    second = intent_envelope_digest(signed.intent, signed.domain)
    changed = signed.intent.model_copy(update={"proposal_nonce": "different-nonce"})
    assert first == second
    assert first.startswith("0x") and len(first) == 66
    assert intent_envelope_digest(changed, signed.domain) != first


def test_typed_http_boundary_returns_machine_readable_arena_without_database():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_operator] = lambda: "test-operator"
    client = TestClient(app)
    response = client.post("/api/strategic/arena", json={
        "deterministic_seed": 17,
        "allocation_mode": "GOVERNED",
        "fill_policy": "PARTIAL_OK",
        "external_condition": "PRICE_LIMIT_BREACH",
    })
    assert response.status_code == 200
    parsed = StrategicArenaResponse.model_validate(response.json())
    assert parsed.conditional.state == "PARTIAL_INTERNAL_ONLY"
    assert parsed.tags.no_real_router
    assert json.dumps(response.json()).find("private_key") == -1


def test_http_boundary_rejects_unknown_fields_and_invalid_conditions():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_operator] = lambda: "test-operator"
    client = TestClient(app)
    assert client.post("/api/strategic/arena", json={"unexpected": True}).status_code == 422
    assert client.post("/api/strategic/arena", json={
        "external_condition": "REAL_ROUTER",
    }).status_code == 422
