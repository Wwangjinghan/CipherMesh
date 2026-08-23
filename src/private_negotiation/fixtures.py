"""Deterministic agent-local fixture adapters for the 100/80 demo.

Private mandate values exist only as local variables in this adapter. Only
commitments, bounded public offers, simulated proof envelopes, signatures and
the disclosed residual enter the protocol service.
"""

from __future__ import annotations

import asyncio
import threading

from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak

from .agreements import acceptance_typed_data, terms_digest
from .canonical import digest_object
from .domain import FillPolicy, ParticipantRole
from .offers import derive_offer_id
from .schemas import (
    AddParticipantRequest,
    AgreementTermsV1,
    CommitTermsRequest,
    CreateSessionRequest,
    FinalizeAgreementRequest,
    NegotiationProofClaimsV1,
    SettleAgreementRequest,
    SubmitOfferRequest,
    SubmitProofRequest,
    TermsAcceptanceV1,
)
from .service import PrivateNegotiationService


VERIFYING_CONTRACT = "0x000000000000000000000000000000000000c1F3"
_BOOTSTRAP_LOCKS: dict[str, threading.Lock] = {}
_BOOTSTRAP_LOCKS_GUARD = threading.Lock()


def demo_fixture_id(deterministic_seed: int, *, generation_id: str | None = None) -> str:
    """Stable v1 bootstrap idempotency key for the deterministic demo."""

    prefix = f"recording-{generation_id}-" if generation_id else ""
    return f"{prefix}seed-{deterministic_seed}"


def _bootstrap_lock(fixture_id: str) -> threading.Lock:
    with _BOOTSTRAP_LOCKS_GUARD:
        return _BOOTSTRAP_LOCKS.setdefault(fixture_id, threading.Lock())


def _key(label: str) -> bytes:
    return keccak(text=f"CipherMesh private-negotiation demo seed 17::{label}")


def _signature(private_key: bytes, typed_data: dict) -> str:
    signed = Account.sign_message(
        encode_typed_data(full_message=typed_data), private_key=private_key
    )
    return "0x" + signed.signature.hex()


async def create_demo(
    service: PrivateNegotiationService,
    *,
    fixture_id: str = "seed-17",
    fill_policy: FillPolicy = FillPolicy.PARTIAL_FINAL,
    external_residual_ready: bool = False,
):
    lock = _bootstrap_lock(fixture_id)
    await asyncio.to_thread(lock.acquire)
    try:
        return await _create_demo(
            service,
            fixture_id=fixture_id,
            fill_policy=fill_policy,
            external_residual_ready=external_residual_ready,
        )
    finally:
        lock.release()


async def _create_demo(
    service: PrivateNegotiationService,
    *,
    fixture_id: str,
    fill_policy: FillPolicy,
    external_residual_ready: bool,
):
    # Stable protocol deadlines keep repeated fixture creation idempotent. They
    # are deliberately public protocol controls, not private mandate fields.
    deadline = 4_102_444_800_000  # 2100-01-01T00:00:00Z
    settlement_deadline = 4_102_444_200_000
    session = await service.create_session(CreateSessionRequest(
        compatibility_tag="BTC-USDT-BILATERAL-V1",
        session_nonce=f"fixture-session-{fixture_id}",
        deadline=deadline,
        verifying_contract=VERIFYING_CONTRACT,
    ))
    if session.status.value == "SETTLED":
        return await service.get_session(session.session_id)

    alice_key = _key("alice-agent")
    bob_key = _key("bob-agent")
    alice_account = Account.from_key(alice_key)
    bob_account = Account.from_key(bob_key)

    # Agent-local only. These dictionaries are never passed to the service,
    # logged, persisted, or returned by the API.
    alice_private_mandate = {
        "target_quantity": "100",
        "private_limit_price": "31000",
        "total_budget": "3100000",
        "urgency": "private",
        "fallback_policy": "private",
    }
    bob_private_mandate = {
        "inventory": "80",
        "private_limit_price": "29000",
        "strategy_parameters": "private",
        "fallback_policy": "private",
    }
    alice_commitment = digest_object("AGENT_LOCAL_MANDATE", {
        "session_id": session.session_id,
        "principal_id": "alice-principal",
        "agent_id": "alice-agent",
        "nonce": f"alice-mandate-{fixture_id}",
        "deadline": deadline,
        "private_mandate": alice_private_mandate,
    })
    bob_commitment = digest_object("AGENT_LOCAL_MANDATE", {
        "session_id": session.session_id,
        "principal_id": "bob-principal",
        "agent_id": "bob-agent",
        "nonce": f"bob-mandate-{fixture_id}",
        "deadline": deadline,
        "private_mandate": bob_private_mandate,
    })

    alice = await service.add_participant(session.session_id, AddParticipantRequest(
        participant_id="alice-participant",
        principal_id="alice-principal",
        agent_id="alice-agent",
        agent_signer_address=alice_account.address,
        role=ParticipantRole.BUYER,
        mandate_commitment=alice_commitment,
        compatibility_tag=session.compatibility_tag,
        participant_nonce=f"alice-participant-{fixture_id}",
        deadline=deadline,
    ))
    bob = await service.add_participant(session.session_id, AddParticipantRequest(
        participant_id="bob-participant",
        principal_id="bob-principal",
        agent_id="bob-agent",
        agent_signer_address=bob_account.address,
        role=ParticipantRole.SELLER,
        mandate_commitment=bob_commitment,
        compatibility_tag=session.compatibility_tag,
        participant_nonce=f"bob-participant-{fixture_id}",
        deadline=deadline,
    ))
    alice_offer = await service.submit_offer(session.session_id, SubmitOfferRequest(
        offer_id=derive_offer_id(
            session_id=session.session_id,
            participant_id=alice.participant_id,
            role=alice.role,
        ),
        participant_id=alice.participant_id,
        principal_id=alice.principal_id,
        agent_id=alice.agent_id,
        role=alice.role,
        asset="BTC",
        settlement_asset="USDT",
        public_quantity="80",
        public_price="30000",
        compatibility_tag=session.compatibility_tag,
        offer_nonce=f"alice-offer-{fixture_id}",
        deadline=deadline,
    ))
    bob_offer = await service.submit_offer(session.session_id, SubmitOfferRequest(
        offer_id=derive_offer_id(
            session_id=session.session_id,
            participant_id=bob.participant_id,
            role=bob.role,
        ),
        participant_id=bob.participant_id,
        principal_id=bob.principal_id,
        agent_id=bob.agent_id,
        role=bob.role,
        asset="BTC",
        settlement_asset="USDT",
        public_quantity="80",
        public_price="30000",
        compatibility_tag=session.compatibility_tag,
        offer_nonce=f"bob-offer-{fixture_id}",
        deadline=deadline,
    ))
    terms = AgreementTermsV1(
        environment=session.environment,
        session_id=session.session_id,
        buyer_participant_id=alice.participant_id,
        seller_participant_id=bob.participant_id,
        asset="BTC",
        settlement_asset="USDT",
        agreed_quantity="80",
        agreed_price="30000",
        settlement_deadline=settlement_deadline,
        fill_policy=fill_policy,
    )
    digest = terms_digest(terms)
    claims = NegotiationProofClaimsV1(
        authority_valid=True,
        quantity_within_mandate=True,
        price_within_private_limit=True,
        funding_or_inventory_sufficient=True,
        mandate_active=True,
        nonce_unused=True,
        terms_digest_accepted=True,
    )
    for participant, offer, label in (
        (alice, alice_offer, "alice"),
        (bob, bob_offer, "bob"),
    ):
        envelope = service.proof_provider.create_fixture_envelope(
            proof_id=f"{label}-fixture-proof-{fixture_id}",
            participant=participant,
            offer_id=offer.offer_id,
            terms_digest=digest,
            proof_nonce=f"{label}-proof-{fixture_id}",
            deadline=deadline,
            claims=claims,
        )
        await service.submit_proof(session.session_id, SubmitProofRequest(envelope=envelope))

    for participant, private_key, label in (
        (alice, alice_key, "alice"),
        (bob, bob_key, "bob"),
    ):
        unsigned = TermsAcceptanceV1(
            session_id=session.session_id,
            participant_id=participant.participant_id,
            principal_id=participant.principal_id,
            agent_id=participant.agent_id,
            agent_signer_address=participant.agent_signer_address,
            terms_digest=digest,
            agreement_nonce=f"{label}-agreement-{fixture_id}",
            deadline=deadline,
            signature="0x" + "00" * 65,
        )
        acceptance = unsigned.model_copy(update={
            "signature": _signature(
                private_key, acceptance_typed_data(session.domain, unsigned)
            )
        })
        await service.commit_terms(
            session.session_id, CommitTermsRequest(acceptance=acceptance)
        )
    agreement = await service.finalize(session.session_id, FinalizeAgreementRequest(
        terms=terms,
        residual_owner_participant_id=alice.participant_id,
        residual_side="BUY",
        residual_quantity="20",
    ))
    await service.settle(
        agreement.agreement_id,
        SettleAgreementRequest(
            expected_version=0,
            external_residual_ready=external_residual_ready,
        ),
    )
    return await service.get_session(session.session_id)
