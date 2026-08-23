from __future__ import annotations

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, update

from src.layer2_cow.application import create_app
from src.config import ENV_FIELDS, clear_settings_cache
from src.layer2_cow.db import ExecutionJobRow, close_db, get_session
from src.private_negotiation.agreements import verify_acceptance, verify_artifact
from src.private_negotiation.domain import FillPolicy, NegotiationError
from src.private_negotiation.fixtures import create_demo as create_protocol_demo
from src.private_negotiation.offers import derive_offer_id
from src.private_negotiation.proofs import FixtureNegotiationProofProvider
from src.private_negotiation.repository import (
    AgreementArtifactRow,
    NegotiationEventRow,
    NegotiationOfferRow,
    NegotiationRepository,
    NegotiationSessionRow,
    load_json,
    participant_model,
    proof_model,
)
from src.private_negotiation.schemas import (
    AgreementArtifactV1,
    NegotiationProofEnvelopeV1,
    TermsAcceptanceV1,
)
from src.private_negotiation.service import PrivateNegotiationService


def run(value):
    return asyncio.run(value)


@pytest.fixture
def client(monkeypatch, tmp_path):
    original = {key: os.environ.get(key) for key in ENV_FIELDS}
    run(close_db())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "DATABASE_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'private-negotiation.db').as_posix()}",
    )
    with TestClient(create_app()) as value:
        yield value
    run(close_db())
    clear_settings_cache()
    for key, prior in original.items():
        if prior is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = prior


def create_demo(client: TestClient) -> dict:
    response = client.post("/api/negotiations/demo", json={"deterministic_seed": 17})
    assert response.status_code == 200, response.text
    return response.json()


def route_request(view: dict) -> dict:
    residual = view["residual"]
    return {
        "owner_principal_id": residual["owner_principal_id"],
        "owner_agent_id": residual["owner_agent_id"],
        "action": "DIRECT_ROUTE_MOCK",
        "action_nonce": "explicit-route-nonce-17",
        "deadline": 4_102_444_800_000,
        "expected_residual_version": residual["version"],
        "approved_venues": ["MOCK_ADAPTER"],
        "maximum_slippage_bps": 50,
        "settlement_recipient": "0x00000000000000000000000000000000000000A1",
        "gas_budget": "0",
    }


def create_open_buyer(client: TestClient, suffix: str) -> tuple[dict, dict]:
    session_response = client.post(
        "/api/negotiations/sessions",
        json={
            "environment": "demo-offline",
            "compatibility_tag": "BTC-USDT-BILATERAL-V1",
            "session_nonce": f"open-session-nonce-{suffix}",
            "deadline": 4_102_444_800_000,
            "chain_id": 31337,
            "verifying_contract": "0x000000000000000000000000000000000000c1F3",
        },
    )
    assert session_response.status_code == 200, session_response.text
    session = session_response.json()
    participant = {
        "participant_id": "alice-participant",
        "principal_id": "alice-principal",
        "agent_id": "alice-agent",
        "agent_signer_address": "0x00000000000000000000000000000000000000A1",
        "role": "BUYER",
        "mandate_commitment": "0x" + "11" * 32,
        "compatibility_tag": session["compatibility_tag"],
        "participant_nonce": f"alice-participant-nonce-{suffix}",
        "deadline": 4_102_444_800_000,
    }
    participant_response = client.post(
        f"/api/negotiations/sessions/{session['session_id']}/participants",
        json=participant,
    )
    assert participant_response.status_code == 200, participant_response.text
    return session, participant_response.json()


def offer_request(session: dict, participant: dict, *, offer_id: str, nonce: str) -> dict:
    return {
        "offer_id": offer_id,
        "participant_id": participant["participant_id"],
        "principal_id": participant["principal_id"],
        "agent_id": participant["agent_id"],
        "role": participant["role"],
        "asset": "BTC",
        "settlement_asset": "USDT",
        "public_quantity": "80",
        "public_price": "30000",
        "compatibility_tag": session["compatibility_tag"],
        "offer_nonce": nonce,
        "deadline": 4_102_444_800_000,
    }


def test_demo_is_bilateral_partial_finality_with_no_automatic_job(client):
    view = create_demo(client)
    assert len(view["participants"]) == 2
    assert {row["role"] for row in view["participants"]} == {"BUYER", "SELLER"}
    assert view["agreement"]["agreed_quantity"] == "80"
    assert view["agreement"]["status"] == "AGREED"
    assert view["settlement"]["status"] == "SETTLED"
    assert view["residual"]["side"] == "BUY"
    assert view["residual"]["quantity"] == "20"
    assert view["residual"]["owner_agent_id"] == "alice-agent"
    assert view["residual"]["status"] == "RETURNED_TO_ORIGINATING_AGENT"
    assert view["execution_jobs"] == []
    assert all(item["proof_mode"] == "FIXTURE" for item in view["proofs"])
    assert all(item["zk_status"] == "SIMULATED" for item in view["proofs"])
    assert all(item["real_zk_negotiation"] is False for item in view["proofs"])


def test_duplicate_demo_finalization_is_idempotent(client):
    first = create_demo(client)
    second = create_demo(client)
    assert second["session"]["session_id"] == first["session"]["session_id"]
    assert second["agreement"]["artifact_digest"] == first["agreement"]["artifact_digest"]
    assert second["settlement"] == first["settlement"]
    assert second["execution_jobs"] == []


def test_concurrent_demo_bootstrap_creates_one_logical_session(client):
    def bootstrap(_):
        return client.post(
            "/api/negotiations/demo", json={"deterministic_seed": 17}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(bootstrap, range(2)))

    assert [response.status_code for response in responses] == [200, 200]
    views = [response.json() for response in responses]
    assert len({view["session"]["session_id"] for view in views}) == 1
    assert len({offer["offer_id"] for offer in views[0]["offers"]}) == 2

    async def counts():
        async with get_session() as db:
            sessions = await db.scalar(
                select(func.count()).select_from(NegotiationSessionRow)
            )
            offers = await db.scalar(
                select(func.count()).select_from(NegotiationOfferRow)
            )
            return sessions, offers

    assert run(counts()) == (1, 2)


def test_refresh_existing_demo_preserves_agreement_residual_and_events(client):
    created = create_demo(client)
    session_id = created["session"]["session_id"]
    first_refresh = client.get(f"/api/negotiations/sessions/{session_id}")
    second_refresh = client.get(f"/api/negotiations/sessions/{session_id}")
    assert first_refresh.status_code == second_refresh.status_code == 200
    first = first_refresh.json()
    second = second_refresh.json()
    assert second["offers"] == first["offers"]
    assert second["agreement"] == first["agreement"]
    assert second["settlement"] == first["settlement"]
    assert second["residual"] == first["residual"]
    assert second["lifecycle"] == first["lifecycle"]
    assert second["agreement"]["agreed_quantity"] == "80"
    assert second["settlement"]["status"] == "SETTLED"
    assert second["residual"]["side"] == "BUY"
    assert second["residual"]["quantity"] == "20"
    assert second["residual"]["owner_agent_id"] == "alice-agent"
    assert second["execution_jobs"] == []


def test_same_offer_id_and_canonical_payload_returns_existing_offer(client):
    session, participant = create_open_buyer(client, "same-offer")
    offer_id = derive_offer_id(
        session_id=session["session_id"],
        participant_id=participant["participant_id"],
        role=participant["role"],
    )
    payload = offer_request(
        session,
        participant,
        offer_id=offer_id,
        nonce="same-offer-nonce-v1",
    )
    path = f"/api/negotiations/sessions/{session['session_id']}/offers"
    first = client.post(path, json=payload)
    second = client.post(path, json=payload)
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()

    async def event_count():
        async with get_session() as db:
            rows = await NegotiationRepository(db).events(session["session_id"])
            return sum(row.event_type == "BOUNDED_OFFER_PROPOSED" for row in rows)

    assert run(event_count()) == 1


def test_same_offer_id_with_altered_payload_remains_replay_conflict(client):
    session, participant = create_open_buyer(client, "altered-offer")
    offer_id = derive_offer_id(
        session_id=session["session_id"],
        participant_id=participant["participant_id"],
        role=participant["role"],
    )
    payload = offer_request(
        session,
        participant,
        offer_id=offer_id,
        nonce="altered-offer-nonce-v1",
    )
    path = f"/api/negotiations/sessions/{session['session_id']}/offers"
    assert client.post(path, json=payload).status_code == 200
    altered = dict(payload)
    altered["public_price"] = "30001"
    rejected = client.post(path, json=altered)
    assert rejected.status_code == 409
    assert rejected.json()["error_code"] == "OFFER_REPLAY_CONFLICT"


def test_same_offer_nonce_with_altered_terms_remains_rejected(client):
    session, participant = create_open_buyer(client, "altered-nonce")
    first = offer_request(
        session,
        participant,
        offer_id="first-offer-altered-nonce",
        nonce="shared-offer-nonce-v1",
    )
    path = f"/api/negotiations/sessions/{session['session_id']}/offers"
    assert client.post(path, json=first).status_code == 200
    altered = dict(first)
    altered["offer_id"] = "second-offer-altered-nonce"
    altered["public_price"] = "30001"
    rejected = client.post(path, json=altered)
    assert rejected.status_code == 409
    assert rejected.json()["error_code"] == "OFFER_NONCE_REPLAY"


def test_offer_id_is_session_scoped_and_cross_session_replay_is_rejected(client):
    first_session, first_participant = create_open_buyer(client, "session-one")
    second_session, second_participant = create_open_buyer(client, "session-two")
    first_derived = derive_offer_id(
        session_id=first_session["session_id"],
        participant_id=first_participant["participant_id"],
        role=first_participant["role"],
    )
    second_derived = derive_offer_id(
        session_id=second_session["session_id"],
        participant_id=second_participant["participant_id"],
        role=second_participant["role"],
    )
    assert first_derived != second_derived
    first_payload = offer_request(
        first_session,
        first_participant,
        offer_id=first_derived,
        nonce="first-session-offer-nonce",
    )
    first_path = (
        f"/api/negotiations/sessions/{first_session['session_id']}/offers"
    )
    assert client.post(first_path, json=first_payload).status_code == 200
    replay = offer_request(
        second_session,
        second_participant,
        offer_id=first_derived,
        nonce="second-session-offer-nonce",
    )
    second_path = (
        f"/api/negotiations/sessions/{second_session['session_id']}/offers"
    )
    rejected = client.post(second_path, json=replay)
    assert rejected.status_code == 409
    assert rejected.json()["error_code"] == "OFFER_REPLAY_CONFLICT"


def test_explicit_residual_route_creates_exactly_one_idempotent_job(client):
    view = create_demo(client)
    residual_id = view["residual"]["residual_id"]
    payload = route_request(view)
    first = client.post(f"/api/residuals/{residual_id}/actions", json=payload)
    second = client.post(f"/api/residuals/{residual_id}/actions", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["execution_job_id"] == second.json()["execution_job_id"]
    refreshed = client.get(
        f"/api/negotiations/sessions/{view['session']['session_id']}"
    ).json()
    assert len(refreshed["execution_jobs"]) == 1
    assert refreshed["execution_jobs"][0]["source"] == "EXPLICIT_RESIDUAL_ACTION"
    assert refreshed["settlement"]["status"] == "SETTLED"
    assert refreshed["settlement"]["quantity"] == "80"
    conflict = dict(payload)
    conflict["maximum_slippage_bps"] = 51
    rejected = client.post(f"/api/residuals/{residual_id}/actions", json=conflict)
    assert rejected.status_code == 409
    assert rejected.json()["error_code"] == "RESIDUAL_ACTION_NONCE_REPLAY"


def test_residual_wrong_principal_and_stale_version_fail_closed(client):
    view = create_demo(client)
    residual_id = view["residual"]["residual_id"]
    payload = route_request(view)
    payload["owner_principal_id"] = "mallory-principal"
    wrong = client.post(f"/api/residuals/{residual_id}/actions", json=payload)
    assert wrong.status_code == 403
    assert wrong.json()["error_code"] == "RESIDUAL_PRINCIPAL_MISMATCH"
    payload = route_request(view)
    payload["expected_residual_version"] = 4
    stale = client.post(f"/api/residuals/{residual_id}/actions", json=payload)
    assert stale.status_code == 409
    assert stale.json()["error_code"] == "RESIDUAL_VERSION_CONFLICT"


def test_continue_negotiation_opens_minimal_new_session_without_original_target(client):
    view = create_demo(client)
    residual = view["residual"]
    payload = {
        "owner_principal_id": residual["owner_principal_id"],
        "owner_agent_id": residual["owner_agent_id"],
        "action": "CONTINUE_NEGOTIATION",
        "action_nonce": "continue-residual-nonce-17",
        "deadline": 4_102_444_800_000,
        "expected_residual_version": 0,
    }
    response = client.post(
        f"/api/residuals/{residual['residual_id']}/actions", json=payload
    )
    assert response.status_code == 200, response.text
    action_id = response.json()["action"]["action_id"]
    detail = client.get(
        f"/api/residuals/{residual['residual_id']}/actions/{action_id}"
    ).json()
    assert detail["next_session_id"]
    continuation = client.get(
        f"/api/negotiations/sessions/{detail['next_session_id']}"
    )
    assert continuation.status_code == 200
    serialized = json.dumps(continuation.json(), sort_keys=True).lower()
    assert "100" not in serialized
    assert "target_quantity" not in serialized
    assert continuation.json()["session"]["status"] == "OPEN"


def test_non_route_residual_action_cannot_smuggle_execution_authority(client):
    view = create_demo(client)
    residual = view["residual"]
    payload = {
        "owner_principal_id": residual["owner_principal_id"],
        "owner_agent_id": residual["owner_agent_id"],
        "action": "CARRY_FORWARD",
        "action_nonce": "carry-forward-nonce-17",
        "deadline": 4_102_444_800_000,
        "expected_residual_version": 0,
        "approved_venues": ["UNEXPECTED_VENUE"],
    }
    response = client.post(
        f"/api/residuals/{residual['residual_id']}/actions", json=payload
    )
    assert response.status_code == 422
    assert response.json()["error_code"] == "REQUEST_VALIDATION_FAILED"


@pytest.mark.parametrize(
    "private_field",
    [
        "private_limit_price",
        "full_target_quantity",
        "total_budget",
        "inventory",
        "urgency",
        "strategy_parameters",
        "fallback_policy",
        "chain_of_thought",
        "private_key",
    ],
)
def test_session_api_rejects_complete_private_mandate_fields(client, private_field):
    payload = {
        "environment": "test",
        "compatibility_tag": "BTC-USDT",
        "session_nonce": "session-nonce-private-scan",
        "deadline": 4_102_444_800_000,
        "chain_id": 31337,
        "verifying_contract": "0x000000000000000000000000000000000000c1F3",
        private_field: "must-not-enter",
    }
    response = client.post("/api/negotiations/sessions", json=payload)
    assert response.status_code == 422
    assert response.json()["error_code"] == "REQUEST_VALIDATION_FAILED"


def test_protocol_tables_have_no_private_mandate_columns(client):
    create_demo(client)

    async def columns():
        async with get_session() as db:
            connection = await db.connection()
            return await connection.run_sync(
                lambda conn: {
                    table: {item["name"] for item in inspect(conn).get_columns(table)}
                    for table in inspect(conn).get_table_names()
                    if table.startswith("negotiation_")
                    or table in {"agreement_artifacts", "residual_positions", "residual_action_requests"}
                }
            )

    forbidden = {
        "private_limit_price", "full_target_quantity", "total_budget", "inventory",
        "urgency", "strategy_parameters", "fallback_policy", "chain_of_thought", "private_key",
    }
    for names in run(columns()).values():
        assert not forbidden.intersection(names)


def test_response_events_and_rows_do_not_leak_private_fixture_values(client):
    view = create_demo(client)
    def keys(value):
        if isinstance(value, dict):
            return {str(key).lower() for key in value} | set().union(
                *(keys(item) for item in value.values()), set()
            )
        if isinstance(value, list):
            return set().union(*(keys(item) for item in value), set())
        return set()

    forbidden_names = [
        "private_limit_price", "target_quantity", "total_budget", "inventory",
        "strategy_parameters", "fallback_policy", "chain_of_thought", "private_key",
    ]
    assert not set(forbidden_names).intersection(keys(view))

    async def durable_payloads():
        async with get_session() as db:
            events = (await db.execute(select(NegotiationEventRow))).scalars().all()
            return " ".join(row.payload_json for row in events).lower()

    persisted = run(durable_payloads())
    assert all(name not in persisted for name in forbidden_names)
    assert "3100000" not in persisted
    assert "29000" not in persisted


def test_fixture_proof_rejects_wrong_commitment_and_mode(client):
    view = create_demo(client)

    async def models():
        async with get_session() as db:
            repo = NegotiationRepository(db)
            participant = participant_model((await repo.participants(view["session"]["session_id"]))[0])
            proof = proof_model((await repo.proofs(view["session"]["session_id"]))[0])
            return participant, proof

    participant, proof = run(models())
    provider = FixtureNegotiationProofProvider()
    wrong_commitment = proof.model_copy(update={"mandate_commitment": "0x" + "11" * 32})
    with pytest.raises(NegotiationError, match="binding") as raised:
        provider.verify(
            wrong_commitment,
            participant=participant,
            expected_terms_digest=proof.terms_digest,
            now_ms=1,
        )
    assert raised.value.code == "PROOF_COMMITMENT_MISMATCH"
    wrong_mode = proof.model_copy(update={"proof_mode": "MOCK"})
    with pytest.raises(NegotiationError) as raised:
        provider.verify(
            wrong_mode,
            participant=participant,
            expected_terms_digest=proof.terms_digest,
            now_ms=1,
        )
    assert raised.value.code == "PROOF_MODE_MISREPRESENTED"


def test_acceptance_wrong_agent_principal_and_signer_are_rejected(client):
    view = create_demo(client)

    async def models():
        async with get_session() as db:
            repo = NegotiationRepository(db)
            participant = participant_model((await repo.participants(view["session"]["session_id"]))[0])
            acceptance_rows = await repo.acceptances(view["session"]["session_id"])
            acceptance_row = acceptance_rows[0]
            session_row = await repo.session(view["session"]["session_id"])
            other = TermsAcceptanceV1.model_validate(load_json(acceptance_rows[1].acceptance_json))
            return participant, TermsAcceptanceV1.model_validate(load_json(acceptance_row.acceptance_json)), other, session_row

    participant, acceptance, other_acceptance, session_row = run(models())
    from src.private_negotiation.repository import session_model
    domain = session_model(session_row).domain
    mutations = [
        ({"session_id": "another-session"}, "CROSS_SESSION_ARTIFACT"),
        ({"agent_id": "wrong-agent"}, "AGENT_MISMATCH"),
        ({"principal_id": "wrong-principal"}, "PRINCIPAL_MISMATCH"),
        ({"agent_signer_address": "0x0000000000000000000000000000000000000001"}, "AGENT_SIGNER_BINDING_MISMATCH"),
        ({"terms_digest": "0x" + "99" * 32}, "TERMS_DIGEST_MISMATCH"),
    ]
    for values, code in mutations:
        with pytest.raises(NegotiationError) as raised:
            verify_acceptance(
                acceptance.model_copy(update=values),
                participant,
                domain,
                expected_terms_digest=acceptance.terms_digest,
                now_ms=1,
            )
        assert raised.value.code == code
    with pytest.raises(NegotiationError) as raised:
        verify_acceptance(
            acceptance.model_copy(update={"signature": other_acceptance.signature}),
            participant,
            domain,
            expected_terms_digest=acceptance.terms_digest,
            now_ms=1,
        )
    assert raised.value.code == "AGREEMENT_WRONG_SIGNER"
    with pytest.raises(NegotiationError) as raised:
        verify_acceptance(
            acceptance,
            participant,
            domain,
            expected_terms_digest=acceptance.terms_digest,
            now_ms=acceptance.deadline,
        )
    assert raised.value.code == "AGREEMENT_ACCEPTANCE_EXPIRED"


@pytest.mark.parametrize("field,value", [("agreed_quantity", "79"), ("agreed_price", "30001")])
def test_agreement_artifact_tampering_is_detected(client, field, value):
    view = create_demo(client)
    artifact = AgreementArtifactV1.model_validate(view["agreement"])
    with pytest.raises(NegotiationError) as raised:
        from decimal import Decimal
        verify_artifact(artifact.model_copy(update={field: Decimal(value)}))
    assert raised.value.code == "AGREEMENT_ARTIFACT_TAMPERED"


def test_residual_failure_does_not_roll_back_settled_agreement(client):
    view = create_demo(client)
    residual_id = view["residual"]["residual_id"]
    response = client.post(
        f"/api/residuals/{residual_id}/actions", json=route_request(view)
    )
    job_id = response.json()["execution_job_id"]

    async def fail_job():
        async with get_session() as db:
            async with db.begin():
                await db.execute(
                    update(ExecutionJobRow)
                    .where(ExecutionJobRow.execution_job_id == job_id)
                    .values(status="DEAD_LETTER", last_error_code="FIXTURE_FAILURE")
                )

    run(fail_job())
    refreshed = client.get(
        f"/api/negotiations/sessions/{view['session']['session_id']}"
    ).json()
    assert refreshed["settlement"]["status"] == "SETTLED"
    assert refreshed["settlement"]["quantity"] == "80"
    assert refreshed["execution_jobs"][0]["status"] == "DEAD_LETTER"


def test_all_or_none_terms_abort_and_release_when_residual_is_not_ready(client):
    create_demo(client)

    async def scenario():
        async with get_session() as db:
            return await create_protocol_demo(
                PrivateNegotiationService(db),
                fixture_id="all-or-none-17",
                fill_policy=FillPolicy.ALL_OR_NONE,
                external_residual_ready=False,
            )

    view = run(scenario())
    assert view.agreement.fill_policy == FillPolicy.ALL_OR_NONE
    assert view.settlement.status == "ABORTED_AND_RELEASED"
    assert view.session.status.value == "ABORTED"
    assert view.execution_jobs == []
    assert view.residual.status.value == "RETURNED_TO_ORIGINATING_AGENT"
