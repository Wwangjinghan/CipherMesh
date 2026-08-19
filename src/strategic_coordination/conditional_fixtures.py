"""Deterministic signed fixtures for the P2-B2 conditional simulation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from eth_account import Account
from eth_account.messages import encode_typed_data

from .conditional_execution import (
    ConditionalPlanRegistry,
    ExecutionPlanState,
    SignedConditionalParticipant,
    execute_signed_conditional_plan,
)
from .fixtures import finalist_scenario
from .models import decimal_text
from .oracle import (
    OraclePolicyV1,
    OracleSnapshotV1,
    create_oracle_snapshot,
    validate_oracle_transition,
)
from .protocol import DelegationMandateV1
from .resource_ledger import InMemoryResourceLedger
from .signed_protocol import (
    IntentEIP712Domain,
    IntentEnvelopeV1,
    IntentSignatureEnvelope,
    MandateEIP712Domain,
    MandateSignatureEnvelope,
    SignedDelegationMandateV1,
    SignedIntentEnvelopeV1,
    build_intent_typed_data,
    build_mandate_typed_data,
    mandate_authority_digest,
)


# Publicly known deterministic fixture keys. Never use these for real funds.
_FIXTURE_PRINCIPAL_KEYS = {
    "sandbox-mandate-a": "0x" + "11" * 32,
    "sandbox-mandate-b": "0x" + "22" * 32,
    "sandbox-mandate-c": "0x" + "33" * 32,
}
_FIXTURE_AGENT_KEYS = {
    "sandbox-mandate-a": "0x" + "44" * 32,
    "sandbox-mandate-b": "0x" + "55" * 32,
    "sandbox-mandate-c": "0x" + "66" * 32,
}

MANDATE_FIXTURE_DOMAIN = MandateEIP712Domain(
    chain_id=31337,
    verifying_contract="0x" + "10" * 20,
)
INTENT_FIXTURE_DOMAIN = IntentEIP712Domain(
    chain_id=31337,
    verifying_contract="0x" + "20" * 20,
)
VALIDATION_TIME = 1_786_000_020
PLAN_DEADLINE = 1_786_000_100


CONDITIONAL_DISCLOSURES = (
    "SIMULATION ONLY",
    "FIXTURE KEYS ONLY",
    "EIP-712 MANDATE SIGNATURE VERIFIED",
    "EIP-712 AGENT INTENT SIGNATURE VERIFIED",
    "APPLICATION-LAYER ORACLE SNAPSHOT",
    "NOT POLICY ZK",
    "NOT PRIVATE MATCHING",
    "NO REAL FUNDS",
    "NO REAL ROUTER",
    "NO REAL SETTLEMENT",
    "READY_TO_COMMIT IS NOT SETTLED",
)


@dataclass(frozen=True, slots=True)
class SignedFinalistFixture:
    participants: tuple[SignedConditionalParticipant, ...]
    coordination_oracle: OracleSnapshotV1
    fresh_execution_oracle: OracleSnapshotV1
    stale_execution_oracle: OracleSnapshotV1
    excessive_drift_oracle: OracleSnapshotV1
    market: object
    config: object


def _signature_hex(signature) -> str:
    rendered = signature.hex()
    return rendered if rendered.startswith("0x") else "0x" + rendered


def sign_mandate_fixture(
    mandate: DelegationMandateV1,
    policy: OraclePolicyV1,
    *,
    principal_key: str,
    agent_address: str,
    domain: MandateEIP712Domain = MANDATE_FIXTURE_DOMAIN,
) -> SignedDelegationMandateV1:
    principal = Account.from_key(principal_key)
    typed = build_mandate_typed_data(
        domain,
        mandate,
        policy,
        principal_address=principal.address,
        authorized_agent_address=agent_address,
    )
    signed = Account.sign_message(
        encode_typed_data(full_message=typed), private_key=principal_key
    )
    return SignedDelegationMandateV1(
        mandate=mandate,
        oracle_policy=policy,
        principal_address=principal.address,
        authorized_agent_address=agent_address,
        domain=domain,
        signature=MandateSignatureEnvelope(
            signature=_signature_hex(signed.signature), key_version=1
        ),
    )


def sign_intent_fixture(
    intent: IntentEnvelopeV1,
    *,
    agent_key: str,
    domain: IntentEIP712Domain = INTENT_FIXTURE_DOMAIN,
) -> SignedIntentEnvelopeV1:
    typed = build_intent_typed_data(domain, intent)
    signed = Account.sign_message(
        encode_typed_data(full_message=typed), private_key=agent_key
    )
    return SignedIntentEnvelopeV1(
        intent=intent,
        domain=domain,
        signature=IntentSignatureEnvelope(
            signature=_signature_hex(signed.signature), key_version=1
        ),
    )


def signed_finalist_fixture(
    *, fill_policy: str = "PARTIAL_OK", seed: int = 17,
) -> SignedFinalistFixture:
    if fill_policy not in {"PARTIAL_OK", "ALL_OR_NONE"}:
        raise ValueError("unsupported conditional fill policy")
    base = finalist_scenario(seed)
    coordination = create_oracle_snapshot(
        schema_version="1",
        oracle_id="fixture-oracle-1",
        market_id="fixture-btc-usdt",
        asset="BTC",
        quote_asset="USDT",
        epoch=17,
        sequence=1,
        price="100",
        observed_at=1_785_999_980,
        valid_until=1_786_000_300,
        source_count=3,
    )
    fresh = create_oracle_snapshot(
        schema_version="1",
        oracle_id="fixture-oracle-1",
        market_id="fixture-btc-usdt",
        asset="BTC",
        quote_asset="USDT",
        epoch=18,
        sequence=2,
        price="100.5",
        observed_at=1_786_000_010,
        valid_until=1_786_000_300,
        source_count=3,
    )
    stale = create_oracle_snapshot(
        schema_version="1",
        oracle_id="fixture-oracle-1",
        market_id="fixture-btc-usdt",
        asset="BTC",
        quote_asset="USDT",
        epoch=18,
        sequence=2,
        price="100.5",
        observed_at=1_785_999_000,
        valid_until=1_786_000_300,
        source_count=3,
    )
    drift = create_oracle_snapshot(
        schema_version="1",
        oracle_id="fixture-oracle-1",
        market_id="fixture-btc-usdt",
        asset="BTC",
        quote_asset="USDT",
        epoch=18,
        sequence=2,
        price="102",
        observed_at=1_786_000_010,
        valid_until=1_786_000_300,
        source_count=3,
    )
    policies = {
        item.mandate_id: OraclePolicyV1(
            allowed_oracle_id="fixture-oracle-1",
            quote_asset="USDT",
            max_oracle_age_seconds=120,
            max_oracle_drift_bps=100,
        )
        for item in base.mandates
    }
    limits = {
        "sandbox-mandate-a": ("101", "20", "80"),
        "sandbox-mandate-b": ("99", "0", "80"),
        "sandbox-mandate-c": ("98.7", "0", "80"),
    }
    proposal_by_mandate = {item.mandate_id: item for item in base.proposals}
    sandbox_by_id = {item.mandate_id: item for item in base.mandates}
    participants: list[SignedConditionalParticipant] = []
    for mandate_id in sorted(sandbox_by_id):
        sandbox = sandbox_by_id[mandate_id]
        proposal = proposal_by_mandate[mandate_id]
        policy_name = fill_policy if proposal.side == "BUY" else "PARTIAL_OK"
        mandate = DelegationMandateV1(
            mandate_id=sandbox.mandate_id,
            principal_id=sandbox.principal_id,
            authorized_agent_id=sandbox.agent_id,
            market_id="fixture-btc-usdt",
            settlement_domain="innovatex-finalist-fixture",
            asset=sandbox.asset,
            side=sandbox.side,
            max_total_quantity=sandbox.maximum_quantity,
            limit_price=limits[mandate_id][0],
            max_external_quantity=limits[mandate_id][1],
            min_fill_quantity=limits[mandate_id][2],
            fill_policy=policy_name,
            valid_from=1_700_000_000,
            expires_at=sandbox.valid_until,
            mandate_nonce=f"signed-mandate-nonce-{sandbox.agent_id}-17",
        )
        principal_key = _FIXTURE_PRINCIPAL_KEYS[mandate_id]
        agent_key = _FIXTURE_AGENT_KEYS[mandate_id]
        agent = Account.from_key(agent_key)
        signed_mandate = sign_mandate_fixture(
            mandate,
            policies[mandate_id],
            principal_key=principal_key,
            agent_address=agent.address,
        )
        authority_digest = mandate_authority_digest(
            mandate,
            policies[mandate_id],
            principal_address=signed_mandate.principal_address,
            authorized_agent_address=signed_mandate.authorized_agent_address,
            domain=MANDATE_FIXTURE_DOMAIN,
        )
        intent = IntentEnvelopeV1(
            proposal_id=proposal.proposal_id,
            mandate_id=mandate.mandate_id,
            mandate_digest=authority_digest,
            principal_id=mandate.principal_id,
            agent_id=mandate.authorized_agent_id,
            agent_address=agent.address,
            market_id=mandate.market_id,
            settlement_domain=mandate.settlement_domain,
            round_id=base.round_id,
            asset=mandate.asset,
            side=mandate.side,
            quantity=proposal.quantity,
            limit_price=proposal.bid_or_ask_price,
            allow_partial=policy_name == "PARTIAL_OK",
            fill_policy=policy_name,
            oracle_id=policies[mandate_id].allowed_oracle_id,
            oracle_epoch=coordination.epoch,
            oracle_snapshot_digest=coordination.snapshot_digest,
            proposal_nonce=f"signed-proposal-nonce-{proposal.proposal_id}",
            round_nonce=f"signed-round-nonce-{proposal.proposal_id}",
            created_at=1_785_999_900,
            expires_at=proposal.expires_at,
        )
        signed_intent = sign_intent_fixture(intent, agent_key=agent_key)
        participants.append(SignedConditionalParticipant(
            signed_mandate=signed_mandate,
            signed_intent=signed_intent,
            expected_principal_address=Account.from_key(principal_key).address,
            sandbox_mandate=sandbox,
            proposal=proposal,
            proposal_salt=base.proposal_salts[proposal.proposal_id],
            reservation_id=f"conditional-reservation-{proposal.proposal_id}",
        ))
    return SignedFinalistFixture(
        participants=tuple(participants),
        coordination_oracle=coordination,
        fresh_execution_oracle=fresh,
        stale_execution_oracle=stale,
        excessive_drift_oracle=drift,
        market=base.market,
        config=base.config,
    )


def run_conditional_scenario(fill_policy: str, external_quote_price: str):
    fixture = signed_finalist_fixture(fill_policy=fill_policy)
    outcome = execute_signed_conditional_plan(
        plan_id=f"conditional-plan-{fill_policy.lower()}-{external_quote_price.replace('.', '-')}",
        participants=fixture.participants,
        coordination_oracle=fixture.coordination_oracle,
        execution_oracle=fixture.fresh_execution_oracle,
        external_quote_price=external_quote_price,
        validation_time=VALIDATION_TIME,
        deadline=PLAN_DEADLINE,
        expected_mandate_domain=MANDATE_FIXTURE_DOMAIN,
        expected_intent_domain=INTENT_FIXTURE_DOMAIN,
        market=fixture.market,
        config=fixture.config,
        ledger=InMemoryResourceLedger(),
        registry=ConditionalPlanRegistry(),
    )
    return fixture, outcome


def run_finalist_conditional_demo(*, scenario: str = "finalist", seed: int = 17) -> dict:
    if scenario != "finalist" or seed != 17:
        raise ValueError("the conditional finalist Fixture supports scenario finalist seed 17 only")
    fixture, partial = run_conditional_scenario("PARTIAL_OK", "102")
    _, aborted = run_conditional_scenario("ALL_OR_NONE", "102")
    _, ready = run_conditional_scenario("ALL_OR_NONE", "100.5")
    stale_rejected = False
    try:
        validate_oracle_transition(
            fixture.coordination_oracle,
            fixture.stale_execution_oracle,
            fixture.participants[0].signed_mandate.oracle_policy,
            market_id="fixture-btc-usdt",
            asset="BTC",
            validation_time=VALIDATION_TIME,
            expected_coordination_epoch=17,
            expected_coordination_digest=fixture.coordination_oracle.snapshot_digest,
        )
    except ValueError:
        stale_rejected = True
    drift_rejected = False
    try:
        validate_oracle_transition(
            fixture.coordination_oracle,
            fixture.excessive_drift_oracle,
            fixture.participants[0].signed_mandate.oracle_policy,
            market_id="fixture-btc-usdt",
            asset="BTC",
            validation_time=VALIDATION_TIME,
            expected_coordination_epoch=17,
            expected_coordination_digest=fixture.coordination_oracle.snapshot_digest,
        )
    except ValueError:
        drift_rejected = True
    consumed = sum((item.consumed for item in ready.snapshots), Decimal("0"))
    return {
        "scenario": scenario,
        "seed": seed,
        "security_level": "SIGNED_FIXTURE_CONDITIONAL_SIMULATION",
        "authority_chain": {
            "mandate_signature_verified": all(
                item.mandate_signature_verified for item in ready.authority_chain
            ),
            "intent_signature_verified": all(
                item.intent_signature_verified for item in ready.authority_chain
            ),
            "mandate_signer_role": "HUMAN_APPROVER_FIXTURE",
            "intent_signer_role": "AUTHORIZED_AGENT_FIXTURE",
            "mandate_digest_bound": all(
                item.mandate_digest_bound for item in ready.authority_chain
            ),
        },
        "oracle": {
            "coordination_epoch": fixture.coordination_oracle.epoch,
            "fresh_snapshot_accepted": ready.oracle_validation.accepted,
            "stale_snapshot_rejected": stale_rejected,
            "excessive_drift_rejected": drift_rejected,
        },
        "allocation": {
            "selected_seller": ready.plan.selected_seller,
            "internal_match": decimal_text(ready.plan.internal_quantity),
            "residual_buy": decimal_text(ready.plan.residual_quantity),
        },
        "policy_matrix": {
            "partial_ok_external_failure": partial.plan.state.value,
            "all_or_none_external_failure": aborted.plan.state.value,
            "all_or_none_success": ready.plan.state.value,
        },
        "settlement": {
            "consumed_quantity": decimal_text(consumed),
            "real_execution": False,
        },
        "disclosures": list(CONDITIONAL_DISCLOSURES),
        "cleanup": "not_required",
    }
