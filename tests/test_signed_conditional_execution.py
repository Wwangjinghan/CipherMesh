from __future__ import annotations

import json
from decimal import Decimal

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from pydantic import ValidationError

from src.cli import main as cli_main
from src.strategic_coordination.conditional_execution import (
    ConditionalPlanRegistry,
    ExecutionPlanState,
    PlanConflictError,
    execute_signed_conditional_plan,
)
from src.strategic_coordination.conditional_fixtures import (
    INTENT_FIXTURE_DOMAIN,
    MANDATE_FIXTURE_DOMAIN,
    PLAN_DEADLINE,
    VALIDATION_TIME,
    run_conditional_scenario,
    sign_intent_fixture,
    signed_finalist_fixture,
)
from src.strategic_coordination.oracle import (
    OraclePolicyV1,
    OracleSnapshotV1,
    create_oracle_snapshot,
    oracle_drift_bps,
    validate_oracle_snapshot,
    validate_oracle_transition,
)
from src.strategic_coordination.resource_ledger import (
    InMemoryResourceLedger,
    LedgerConflictError,
    NonceReplayError,
)
from src.strategic_coordination.protocol import IntentReservationRequest
from src.strategic_coordination.signed_protocol import (
    INTENT_EIP712_PRIMARY_TYPE,
    MANDATE_EIP712_PRIMARY_TYPE,
    IntentEIP712Domain,
    IntentSignatureEnvelope,
    MandateEIP712Domain,
    MandateSignatureEnvelope,
    build_intent_typed_data,
    build_mandate_typed_data,
    verify_authority_chain,
    verify_signed_mandate,
)


AGENT_KEYS = {
    "sandbox-mandate-a": "0x" + "44" * 32,
    "sandbox-mandate-b": "0x" + "55" * 32,
    "sandbox-mandate-c": "0x" + "66" * 32,
}
WRONG_KEY = "0x" + "77" * 32


def _participant(fixture, mandate_id="sandbox-mandate-a"):
    return next(
        item for item in fixture.participants
        if item.signed_mandate.mandate.mandate_id == mandate_id
    )


def _execute(
    fixture,
    *,
    participants=None,
    execution_oracle=None,
    external_quote="100.5",
    plan_id="test-conditional-plan",
    ledger=None,
    registry=None,
    mandate_domain=MANDATE_FIXTURE_DOMAIN,
    intent_domain=INTENT_FIXTURE_DOMAIN,
):
    return execute_signed_conditional_plan(
        plan_id=plan_id,
        participants=participants or fixture.participants,
        coordination_oracle=fixture.coordination_oracle,
        execution_oracle=execution_oracle or fixture.fresh_execution_oracle,
        external_quote_price=external_quote,
        validation_time=VALIDATION_TIME,
        deadline=PLAN_DEADLINE,
        expected_mandate_domain=mandate_domain,
        expected_intent_domain=intent_domain,
        market=fixture.market,
        config=fixture.config,
        ledger=ledger or InMemoryResourceLedger(),
        registry=registry or ConditionalPlanRegistry(),
    )


def _replace_signed_mandate(participant, signed_mandate):
    return participant.model_copy(update={"signed_mandate": signed_mandate})


def _replace_signed_intent(participant, signed_intent):
    return participant.model_copy(update={"signed_intent": signed_intent})


def _sign_raw_typed(typed, key):
    value = Account.sign_message(encode_typed_data(full_message=typed), private_key=key)
    rendered = value.signature.hex()
    return rendered if rendered.startswith("0x") else "0x" + rendered


def test_mandate_and_intent_use_independent_eip712_domains_and_types():
    assert MANDATE_FIXTURE_DOMAIN.name != INTENT_FIXTURE_DOMAIN.name
    assert MANDATE_EIP712_PRIMARY_TYPE != INTENT_EIP712_PRIMARY_TYPE
    assert MANDATE_EIP712_PRIMARY_TYPE != "CipherMeshApprovalV1"
    assert INTENT_EIP712_PRIMARY_TYPE != "CipherMeshApprovalV1"


def test_valid_human_mandate_signature_is_accepted_deterministically():
    participant = _participant(signed_finalist_fixture())
    signed = participant.signed_mandate
    first = verify_signed_mandate(
        signed,
        validation_time=VALIDATION_TIME,
        expected_principal_address=signed.principal_address,
        expected_domain=MANDATE_FIXTURE_DOMAIN,
    )
    second = verify_signed_mandate(
        signed,
        validation_time=VALIDATION_TIME,
        expected_principal_address=signed.principal_address,
        expected_domain=MANDATE_FIXTURE_DOMAIN,
    )
    assert first == second == signed.principal_address


def test_wrong_human_signer_is_rejected():
    participant = _participant(signed_finalist_fixture())
    signed = participant.signed_mandate
    typed = build_mandate_typed_data(
        signed.domain,
        signed.mandate,
        signed.oracle_policy,
        principal_address=signed.principal_address,
        authorized_agent_address=signed.authorized_agent_address,
    )
    wrong_signature = MandateSignatureEnvelope(
        signature=_sign_raw_typed(typed, WRONG_KEY), key_version=1
    )
    tampered = signed.model_copy(update={"signature": wrong_signature})
    with pytest.raises(ValueError, match="MANDATE_SIGNER_MISMATCH"):
        verify_signed_mandate(
            tampered,
            validation_time=VALIDATION_TIME,
            expected_principal_address=signed.principal_address,
            expected_domain=MANDATE_FIXTURE_DOMAIN,
        )


@pytest.mark.parametrize(
    "domain",
    [
        MandateEIP712Domain(chain_id=31338, verifying_contract="0x" + "10" * 20),
        MandateEIP712Domain(chain_id=31337, verifying_contract="0x" + "11" * 20),
    ],
)
def test_mandate_chain_or_contract_tampering_is_rejected(domain):
    participant = _participant(signed_finalist_fixture())
    tampered = participant.signed_mandate.model_copy(update={"domain": domain})
    with pytest.raises(ValueError, match="MANDATE_EIP712_DOMAIN_MISMATCH"):
        verify_signed_mandate(
            tampered,
            validation_time=VALIDATION_TIME,
            expected_principal_address=tampered.principal_address,
            expected_domain=MANDATE_FIXTURE_DOMAIN,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_total_quantity", Decimal("101")),
        ("limit_price", Decimal("100")),
        ("authorized_agent_id", "different-agent"),
        ("market_id", "different-market"),
        ("expires_at", 1_999_999_999),
    ],
)
def test_signed_mandate_field_tampering_is_rejected(field, value):
    participant = _participant(signed_finalist_fixture())
    signed = participant.signed_mandate
    mandate = signed.mandate.model_copy(update={field: value})
    tampered = signed.model_copy(update={"mandate": mandate})
    with pytest.raises(ValueError, match="MANDATE_SIGNER_MISMATCH"):
        verify_signed_mandate(
            tampered,
            validation_time=VALIDATION_TIME,
            expected_principal_address=signed.principal_address,
            expected_domain=MANDATE_FIXTURE_DOMAIN,
        )


@pytest.mark.parametrize("validation_time", [1_699_999_999, 2_000_000_000])
def test_not_yet_valid_or_expired_mandate_is_rejected(validation_time):
    signed = _participant(signed_finalist_fixture()).signed_mandate
    with pytest.raises(ValueError, match="MANDATE_NOT_ACTIVE"):
        verify_signed_mandate(
            signed,
            validation_time=validation_time,
            expected_principal_address=signed.principal_address,
            expected_domain=MANDATE_FIXTURE_DOMAIN,
        )


def test_authorized_agent_intent_and_complete_chain_are_accepted():
    participant = _participant(signed_finalist_fixture())
    result = verify_authority_chain(
        participant.signed_mandate,
        participant.signed_intent,
        validation_time=VALIDATION_TIME,
        expected_principal_address=participant.expected_principal_address,
        expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
        expected_intent_domain=INTENT_FIXTURE_DOMAIN,
    )
    assert result.mandate_signature_verified
    assert result.intent_signature_verified
    assert result.mandate_digest_bound


def test_unauthorized_agent_signature_is_rejected():
    participant = _participant(signed_finalist_fixture())
    typed = build_intent_typed_data(
        participant.signed_intent.domain, participant.signed_intent.intent
    )
    wrong = participant.signed_intent.model_copy(update={
        "signature": IntentSignatureEnvelope(
            signature=_sign_raw_typed(typed, WRONG_KEY), key_version=1
        )
    })
    with pytest.raises(ValueError, match="INTENT_SIGNER_NOT_AUTHORIZED"):
        verify_authority_chain(
            participant.signed_mandate,
            wrong,
            validation_time=VALIDATION_TIME,
            expected_principal_address=participant.expected_principal_address,
            expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
            expected_intent_domain=INTENT_FIXTURE_DOMAIN,
        )


@pytest.mark.parametrize(
    "domain",
    [
        IntentEIP712Domain(chain_id=31338, verifying_contract="0x" + "20" * 20),
        IntentEIP712Domain(chain_id=31337, verifying_contract="0x" + "21" * 20),
    ],
)
def test_intent_chain_or_contract_tampering_is_rejected(domain):
    participant = _participant(signed_finalist_fixture())
    tampered = participant.signed_intent.model_copy(update={"domain": domain})
    with pytest.raises(ValueError, match="INTENT_EIP712_DOMAIN_MISMATCH"):
        verify_authority_chain(
            participant.signed_mandate,
            tampered,
            validation_time=VALIDATION_TIME,
            expected_principal_address=participant.expected_principal_address,
            expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
            expected_intent_domain=INTENT_FIXTURE_DOMAIN,
        )


def test_mandate_digest_mismatch_is_rejected_even_when_agent_resigns():
    participant = _participant(signed_finalist_fixture())
    intent = participant.signed_intent.intent.model_copy(
        update={"mandate_digest": "0x" + "aa" * 32}
    )
    resigned = sign_intent_fixture(intent, agent_key=AGENT_KEYS[intent.mandate_id])
    with pytest.raises(ValueError, match="MANDATE_DIGEST_MISMATCH"):
        verify_authority_chain(
            participant.signed_mandate,
            resigned,
            validation_time=VALIDATION_TIME,
            expected_principal_address=participant.expected_principal_address,
            expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
            expected_intent_domain=INTENT_FIXTURE_DOMAIN,
        )


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("round_id", "wrong-round", "PROPOSAL_ROUND_MISMATCH"),
        ("market_id", "wrong-market", "MARKET_MISMATCH"),
        ("asset", "ETH", "ASSET_MISMATCH"),
        ("side", "SELL", "SIDE_MISMATCH"),
    ],
)
def test_resigned_wrong_round_market_asset_or_side_is_rejected(field, value, match):
    participant = _participant(signed_finalist_fixture())
    intent = participant.signed_intent.intent.model_copy(update={field: value})
    resigned = sign_intent_fixture(intent, agent_key=AGENT_KEYS[intent.mandate_id])
    changed = _replace_signed_intent(participant, resigned)
    fixture = signed_finalist_fixture()
    participants = tuple(changed if item.proposal.proposal_id == participant.proposal.proposal_id else item
                         for item in fixture.participants)
    with pytest.raises(ValueError, match=match):
        _execute(fixture, participants=participants)


def test_post_signature_proposal_field_tampering_is_rejected():
    fixture = signed_finalist_fixture()
    participant = _participant(fixture)
    intent = participant.signed_intent.intent.model_copy(update={"quantity": Decimal("99")})
    tampered = participant.signed_intent.model_copy(update={"intent": intent})
    changed = _replace_signed_intent(participant, tampered)
    participants = tuple(changed if item.proposal.proposal_id == participant.proposal.proposal_id else item
                         for item in fixture.participants)
    with pytest.raises(ValueError):
        _execute(fixture, participants=participants)


def test_signature_failure_does_not_register_mandate_or_consume_nonce():
    fixture = signed_finalist_fixture()
    participant = _participant(fixture)
    typed = build_intent_typed_data(participant.signed_intent.domain, participant.signed_intent.intent)
    wrong = participant.signed_intent.model_copy(update={
        "signature": IntentSignatureEnvelope(signature=_sign_raw_typed(typed, WRONG_KEY), key_version=1)
    })
    changed = _replace_signed_intent(participant, wrong)
    participants = tuple(changed if item.proposal.proposal_id == participant.proposal.proposal_id else item
                         for item in fixture.participants)
    ledger = InMemoryResourceLedger()
    with pytest.raises(ValueError, match="INTENT_SIGNER_NOT_AUTHORIZED"):
        _execute(fixture, participants=participants, ledger=ledger)
    assert not ledger.has_mandate(participant.signed_mandate.mandate.mandate_id)
    assert _execute(fixture, ledger=ledger).plan.state == ExecutionPlanState.READY_TO_COMMIT


def test_signed_proposal_and_round_nonce_replay_are_rejected():
    fixture = signed_finalist_fixture()
    ledger = InMemoryResourceLedger()
    _execute(fixture, ledger=ledger, plan_id="first-plan")
    replayed = tuple(
        item.model_copy(update={"reservation_id": f"replay-{item.reservation_id}"})
        for item in fixture.participants
    )
    with pytest.raises(NonceReplayError):
        _execute(fixture, participants=replayed, ledger=ledger, plan_id="replay-plan")


def test_signed_round_nonce_replay_is_independently_rejected_without_mutation():
    fixture = signed_finalist_fixture()
    ledger = InMemoryResourceLedger()
    first = _execute(fixture, ledger=ledger, plan_id="first-plan")
    before = {item.mandate_id: ledger.snapshot(item.mandate_id) for item in first.snapshots}
    replayed = []
    for participant in fixture.participants:
        intent = participant.signed_intent.intent.model_copy(update={
            "proposal_nonce": f"fresh-{participant.signed_intent.intent.proposal_nonce}"
        })
        resigned = sign_intent_fixture(
            intent, agent_key=AGENT_KEYS[intent.mandate_id]
        )
        replayed.append(participant.model_copy(update={
            "signed_intent": resigned,
            "reservation_id": f"round-replay-{participant.reservation_id}",
        }))
    with pytest.raises(NonceReplayError, match="ROUND_NONCE_REPLAY"):
        _execute(
            fixture,
            participants=tuple(replayed),
            ledger=ledger,
            plan_id="round-replay-plan",
        )
    assert before == {key: ledger.snapshot(key) for key in before}


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("oracle_epoch", 16, "INTENT_ORACLE_EPOCH_MISMATCH"),
        ("oracle_snapshot_digest", "0x" + "cd" * 32, "INTENT_ORACLE_DIGEST_MISMATCH"),
    ],
)
def test_intent_cannot_substitute_coordination_oracle(field, value, match):
    fixture = signed_finalist_fixture()
    participant = _participant(fixture)
    intent = participant.signed_intent.intent.model_copy(update={field: value})
    resigned = sign_intent_fixture(intent, agent_key=AGENT_KEYS[intent.mandate_id])
    changed = _replace_signed_intent(participant, resigned)
    participants = tuple(
        changed if item.proposal.proposal_id == participant.proposal.proposal_id else item
        for item in fixture.participants
    )
    ledger = InMemoryResourceLedger()
    with pytest.raises(ValueError, match=match):
        _execute(fixture, participants=participants, ledger=ledger)
    assert not ledger.has_mandate(intent.mandate_id)


def test_valid_fresh_oracle_snapshot_is_accepted():
    fixture = signed_finalist_fixture()
    result = validate_oracle_snapshot(
        fixture.coordination_oracle,
        _participant(fixture).signed_mandate.oracle_policy,
        market_id="fixture-btc-usdt",
        asset="BTC",
        validation_time=VALIDATION_TIME,
    )
    assert result.accepted


def test_stale_oracle_is_rejected():
    fixture = signed_finalist_fixture()
    with pytest.raises(ValueError, match="ORACLE_SNAPSHOT_STALE"):
        _execute(fixture, execution_oracle=fixture.stale_execution_oracle)


def test_future_oracle_timestamp_is_rejected():
    fixture = signed_finalist_fixture()
    future = create_oracle_snapshot(
        oracle_id="fixture-oracle-1", market_id="fixture-btc-usdt",
        asset="BTC", quote_asset="USDT", epoch=18, sequence=2, price="100.5",
        observed_at=VALIDATION_TIME + 1, valid_until=VALIDATION_TIME + 100, source_count=3,
    )
    with pytest.raises(ValueError, match="ORACLE_OBSERVED_IN_FUTURE"):
        _execute(fixture, execution_oracle=future)


def test_expired_oracle_snapshot_is_rejected():
    fixture = signed_finalist_fixture()
    expired = create_oracle_snapshot(
        oracle_id="fixture-oracle-1", market_id="fixture-btc-usdt",
        asset="BTC", quote_asset="USDT", epoch=18, sequence=2, price="100.5",
        observed_at=VALIDATION_TIME - 10, valid_until=VALIDATION_TIME, source_count=3,
    )
    with pytest.raises(ValueError, match="ORACLE_SNAPSHOT_EXPIRED"):
        _execute(fixture, execution_oracle=expired)


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("oracle_id", "wrong-oracle", "ORACLE_ID_MISMATCH"),
        ("market_id", "wrong-market", "ORACLE_MARKET_MISMATCH"),
        ("asset", "ETH", "ORACLE_ASSET_MISMATCH"),
    ],
)
def test_wrong_oracle_identity_is_rejected(field, value, match):
    fixture = signed_finalist_fixture()
    raw = fixture.fresh_execution_oracle.model_dump(mode="python", exclude={"snapshot_digest"})
    raw[field] = value
    changed = create_oracle_snapshot(**raw)
    with pytest.raises(ValueError, match=match):
        _execute(fixture, execution_oracle=changed)


def test_oracle_epoch_rollback_is_rejected():
    fixture = signed_finalist_fixture()
    raw = fixture.fresh_execution_oracle.model_dump(mode="python", exclude={"snapshot_digest"})
    raw["epoch"] = 16
    changed = create_oracle_snapshot(**raw)
    with pytest.raises(ValueError, match="ORACLE_EPOCH_ROLLBACK"):
        _execute(fixture, execution_oracle=changed)


def test_oracle_digest_mismatch_is_rejected():
    fixture = signed_finalist_fixture()
    changed = fixture.fresh_execution_oracle.model_copy(
        update={"snapshot_digest": "0x" + "ab" * 32}
    )
    with pytest.raises(ValueError, match="ORACLE_SNAPSHOT_DIGEST_MISMATCH"):
        _execute(fixture, execution_oracle=changed)


def test_drift_at_boundary_is_accepted_and_above_is_rejected():
    fixture = signed_finalist_fixture()
    raw = fixture.fresh_execution_oracle.model_dump(mode="python", exclude={"snapshot_digest"})
    boundary = create_oracle_snapshot(**{**raw, "price": "101"})
    accepted = _execute(fixture, execution_oracle=boundary)
    assert accepted.oracle_validation.drift_bps == Decimal("100")
    excessive = create_oracle_snapshot(**{**raw, "price": "101.00000001"})
    with pytest.raises(ValueError, match="ORACLE_PRICE_DRIFT_EXCEEDED"):
        _execute(fixture, execution_oracle=excessive)


def test_oracle_financial_values_reject_binary_float():
    with pytest.raises((ValueError, ValidationError), match="binary float"):
        create_oracle_snapshot(
            oracle_id="fixture-oracle-1", market_id="fixture-btc-usdt",
            asset="BTC", quote_asset="USDT", epoch=1, sequence=1, price=100.5,
            observed_at=1, valid_until=2, source_count=1,
        )
    assert oracle_drift_bps(Decimal("100"), Decimal("100.5")) == Decimal("50")


def test_oracle_failure_does_not_mutate_ledger():
    fixture = signed_finalist_fixture()
    ledger = InMemoryResourceLedger()
    with pytest.raises(ValueError, match="ORACLE_PRICE_DRIFT_EXCEEDED"):
        _execute(fixture, execution_oracle=fixture.excessive_drift_oracle, ledger=ledger)
    assert not ledger.has_mandate("sandbox-mandate-a")


def test_partial_ok_external_failure_keeps_internal_80_and_releases_20():
    _, outcome = run_conditional_scenario("PARTIAL_OK", "102")
    snapshots = {item.mandate_id: item for item in outcome.snapshots}
    buyer = snapshots["sandbox-mandate-a"]
    assert outcome.plan.state == ExecutionPlanState.PARTIAL_INTERNAL_ONLY
    assert buyer.allocated == Decimal("80")
    assert buyer.reserved == Decimal("0")
    assert buyer.available == Decimal("20")
    assert buyer.consumed == Decimal("0")
    assert all(item.invariant_holds for item in outcome.snapshots)


def test_all_or_none_failure_releases_buyer_and_selected_seller():
    _, outcome = run_conditional_scenario("ALL_OR_NONE", "102")
    snapshots = {item.mandate_id: item for item in outcome.snapshots}
    assert outcome.plan.state == ExecutionPlanState.ABORTED_AND_RELEASED
    assert snapshots["sandbox-mandate-a"].available == Decimal("100")
    assert snapshots["sandbox-mandate-b"].available == Decimal("80")
    assert snapshots["sandbox-mandate-a"].allocated == Decimal("0")
    assert snapshots["sandbox-mandate-b"].allocated == Decimal("0")
    assert all(item.consumed == Decimal("0") for item in snapshots.values())
    assert all(item.invariant_holds for item in snapshots.values())


def test_all_or_none_bundle_cas_failure_is_atomic():
    fixture = signed_finalist_fixture(fill_policy="ALL_OR_NONE")
    selected = [
        _participant(fixture, "sandbox-mandate-a"),
        _participant(fixture, "sandbox-mandate-b"),
    ]
    ledger = InMemoryResourceLedger()
    for participant in selected:
        mandate = participant.signed_mandate.mandate
        intent = participant.signed_intent.intent
        ledger.register_mandate(mandate)
        ledger.reserve(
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
                expected_ledger_version=0,
            ),
            now=VALIDATION_TIME,
        )
        ledger.allocate(
            participant.reservation_id,
            "80",
            expected_version=1,
            external_residual_pending=intent.side == "BUY",
        )
    before = {
        item.signed_mandate.mandate.mandate_id: ledger.snapshot(
            item.signed_mandate.mandate.mandate_id
        ) for item in selected
    }
    with pytest.raises(LedgerConflictError):
        ledger.abort_bundle(
            tuple(item.reservation_id for item in selected),
            expected_versions={
                "sandbox-mandate-a": 2,
                "sandbox-mandate-b": 1,
            },
        )
    assert before == {key: ledger.snapshot(key) for key in before}


def test_all_or_none_success_is_ready_but_never_consumed():
    _, outcome = run_conditional_scenario("ALL_OR_NONE", "100.5")
    snapshots = {item.mandate_id: item for item in outcome.snapshots}
    assert outcome.plan.state == ExecutionPlanState.READY_TO_COMMIT
    assert outcome.plan.preflight.accepted
    assert snapshots["sandbox-mandate-a"].allocated == Decimal("80")
    assert snapshots["sandbox-mandate-a"].reserved == Decimal("20")
    assert snapshots["sandbox-mandate-b"].allocated == Decimal("80")
    assert all(item.consumed == Decimal("0") for item in snapshots.values())
    assert all(item.invariant_holds for item in snapshots.values())


def test_repeated_preflight_is_idempotent_without_version_changes():
    fixture = signed_finalist_fixture(fill_policy="ALL_OR_NONE")
    ledger = InMemoryResourceLedger()
    registry = ConditionalPlanRegistry()
    first = _execute(fixture, ledger=ledger, registry=registry)
    versions = {item.mandate_id: item.version for item in first.snapshots}
    second = _execute(fixture, ledger=ledger, registry=registry)
    assert second == first
    assert {item.mandate_id: ledger.snapshot(item.mandate_id).version for item in first.snapshots} == versions


def test_conflicting_plan_id_reuse_fails_closed():
    fixture = signed_finalist_fixture(fill_policy="ALL_OR_NONE")
    ledger = InMemoryResourceLedger()
    registry = ConditionalPlanRegistry()
    _execute(fixture, ledger=ledger, registry=registry, external_quote="100.5")
    before = {item.signed_mandate.mandate.mandate_id: ledger.snapshot(
        item.signed_mandate.mandate.mandate_id
    ) for item in fixture.participants}
    with pytest.raises(PlanConflictError, match="PLAN_ID_CONFLICT"):
        _execute(fixture, ledger=ledger, registry=registry, external_quote="100.6")
    assert before == {key: ledger.snapshot(key) for key in before}


def test_governed_allocation_regression_is_80_20_seller_b():
    _, outcome = run_conditional_scenario("ALL_OR_NONE", "100.5")
    assert outcome.plan.selected_seller == "agent-b-principal"
    assert outcome.plan.internal_quantity == Decimal("80")
    assert outcome.plan.residual_quantity == Decimal("20")
    assert outcome.allocation.external_flow_reduction == Decimal("160") / Decimal("180")


def test_conditional_cli_is_deterministic_disclosed_and_has_no_private_keys(capsys):
    args = ["strategic-conditional-demo", "--scenario", "finalist", "--seed", "17"]
    assert cli_main(args) == 0
    first = capsys.readouterr().out
    assert cli_main(args) == 0
    second = capsys.readouterr().out
    assert first == second
    body = json.loads(first)
    assert body["policy_matrix"] == {
        "all_or_none_external_failure": "ABORTED_AND_RELEASED",
        "all_or_none_success": "READY_TO_COMMIT",
        "partial_ok_external_failure": "PARTIAL_INTERNAL_ONLY",
    }
    assert body["settlement"] == {"consumed_quantity": "0", "real_execution": False}
    assert "FIXTURE KEYS ONLY" in body["disclosures"]
    assert "READY_TO_COMMIT IS NOT SETTLED" in body["disclosures"]
    assert "private_key" not in first.lower()
    assert "0x" + "44" * 32 not in first
