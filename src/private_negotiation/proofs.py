"""Honest simulated proof-provider boundary for private negotiation."""

from __future__ import annotations

from typing import Protocol

from .canonical import digest_object
from .domain import NegotiationError
from .schemas import (
    NegotiationProofClaimsV1,
    NegotiationProofEnvelopeV1,
    SessionParticipantV1,
)


class NegotiationProofProvider(Protocol):
    mode: str
    zk_status: str
    real_zk_negotiation: bool

    def create_fixture_envelope(
        self,
        *,
        proof_id: str,
        participant: SessionParticipantV1,
        offer_id: str,
        terms_digest: str,
        proof_nonce: str,
        deadline: int,
        claims: NegotiationProofClaimsV1,
    ) -> NegotiationProofEnvelopeV1: ...

    def verify(
        self,
        envelope: NegotiationProofEnvelopeV1,
        *,
        participant: SessionParticipantV1,
        expected_terms_digest: str,
        now_ms: int,
    ) -> NegotiationProofEnvelopeV1: ...


def _public_inputs(envelope: NegotiationProofEnvelopeV1 | dict) -> dict:
    raw = envelope if isinstance(envelope, dict) else envelope.model_dump(mode="json")
    return {
        "schema_version": raw["schema_version"],
        "session_id": raw["session_id"],
        "participant_id": raw["participant_id"],
        "principal_id": raw["principal_id"],
        "agent_id": raw["agent_id"],
        "mandate_commitment": raw["mandate_commitment"],
        "offer_id": raw["offer_id"],
        "terms_digest": raw["terms_digest"],
        "proof_nonce": raw["proof_nonce"],
        "deadline": raw["deadline"],
        "claims": raw["claims"],
        "proof_mode": raw["proof_mode"],
        "zk_status": raw["zk_status"],
        "real_zk_negotiation": raw["real_zk_negotiation"],
    }


class FixtureNegotiationProofProvider:
    """Deterministic fixture evidence, explicitly not a real ZK proof."""

    mode = "FIXTURE"
    zk_status = "SIMULATED"
    real_zk_negotiation = False

    def create_fixture_envelope(
        self,
        *,
        proof_id: str,
        participant: SessionParticipantV1,
        offer_id: str,
        terms_digest: str,
        proof_nonce: str,
        deadline: int,
        claims: NegotiationProofClaimsV1,
    ) -> NegotiationProofEnvelopeV1:
        payload = {
            "schema_version": "1",
            "session_id": participant.session_id,
            "participant_id": participant.participant_id,
            "principal_id": participant.principal_id,
            "agent_id": participant.agent_id,
            "mandate_commitment": participant.mandate_commitment,
            "offer_id": offer_id,
            "terms_digest": terms_digest,
            "proof_nonce": proof_nonce,
            "deadline": deadline,
            "claims": claims.model_dump(mode="json"),
            "proof_mode": self.mode,
            "zk_status": self.zk_status,
            "real_zk_negotiation": self.real_zk_negotiation,
        }
        public_inputs_digest = digest_object("NEGOTIATION_PROOF_PUBLIC_INPUTS", payload)
        proof_digest = digest_object(
            "FIXTURE_NEGOTIATION_PROOF",
            {"public_inputs_digest": public_inputs_digest, "provider_version": "fixture-v1"},
        )
        return NegotiationProofEnvelopeV1(
            proof_id=proof_id,
            public_inputs_digest=public_inputs_digest,
            proof_digest=proof_digest,
            verified=claims.all_satisfied(),
            **payload,
        )

    def verify(
        self,
        envelope: NegotiationProofEnvelopeV1,
        *,
        participant: SessionParticipantV1,
        expected_terms_digest: str,
        now_ms: int,
    ) -> NegotiationProofEnvelopeV1:
        bindings = {
            "CROSS_SESSION_ARTIFACT": envelope.session_id == participant.session_id,
            "PARTICIPANT_MISMATCH": envelope.participant_id == participant.participant_id,
            "PRINCIPAL_MISMATCH": envelope.principal_id == participant.principal_id,
            "AGENT_MISMATCH": envelope.agent_id == participant.agent_id,
            "PROOF_COMMITMENT_MISMATCH": envelope.mandate_commitment == participant.mandate_commitment,
            "TERMS_DIGEST_MISMATCH": envelope.terms_digest == expected_terms_digest,
            "PROOF_MODE_MISREPRESENTED": (
                envelope.proof_mode == self.mode
                and envelope.zk_status == self.zk_status
                and envelope.real_zk_negotiation is False
            ),
        }
        failures = [code for code, valid in bindings.items() if not valid]
        if failures:
            raise NegotiationError(failures[0], "negotiation proof binding failed")
        if now_ms >= envelope.deadline:
            raise NegotiationError("NEGOTIATION_PROOF_EXPIRED", "negotiation proof has expired")
        public_inputs_digest = digest_object(
            "NEGOTIATION_PROOF_PUBLIC_INPUTS", _public_inputs(envelope)
        )
        proof_digest = digest_object(
            "FIXTURE_NEGOTIATION_PROOF",
            {"public_inputs_digest": public_inputs_digest, "provider_version": "fixture-v1"},
        )
        if envelope.public_inputs_digest != public_inputs_digest or envelope.proof_digest != proof_digest:
            raise NegotiationError("NEGOTIATION_PROOF_TAMPERED", "proof digest does not match public inputs")
        if not envelope.verified or not envelope.claims.all_satisfied():
            raise NegotiationError("NEGOTIATION_CONSTRAINT_NOT_SATISFIED", "fixture claims did not all pass")
        return envelope


class MockNegotiationProofProvider(FixtureNegotiationProofProvider):
    """Negative-test provider; never selected by accepted profiles."""

    mode = "MOCK"

