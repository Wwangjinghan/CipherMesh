"""Session-scoped EIP-712 acceptance and Agreement Artifact integrity."""

from __future__ import annotations

from typing import Any

from eth_utils import to_checksum_address

from src.crypto_governance.signatures import recover_approval_signer, text_hash

from .canonical import digest_object
from .domain import NegotiationError
from .schemas import (
    AgreementArtifactV1,
    AgreementTermsV1,
    NegotiationDomainV1,
    SessionParticipantV1,
    TermsAcceptanceV1,
)


PRIMARY_TYPE = "CipherMeshNegotiationAcceptanceV1"


def terms_digest(terms: AgreementTermsV1) -> str:
    return digest_object("AGREEMENT_TERMS", terms)


def acceptance_typed_data(
    domain: NegotiationDomainV1,
    acceptance: TermsAcceptanceV1,
) -> dict[str, Any]:
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            PRIMARY_TYPE: [
                {"name": "schemaVersionHash", "type": "bytes32"},
                {"name": "environmentHash", "type": "bytes32"},
                {"name": "sessionIdHash", "type": "bytes32"},
                {"name": "participantIdHash", "type": "bytes32"},
                {"name": "principalIdHash", "type": "bytes32"},
                {"name": "agentIdHash", "type": "bytes32"},
                {"name": "agentSigner", "type": "address"},
                {"name": "termsDigest", "type": "bytes32"},
                {"name": "agreementNonceHash", "type": "bytes32"},
                {"name": "deadline", "type": "uint64"},
            ],
        },
        "primaryType": PRIMARY_TYPE,
        "domain": {
            "name": "CipherMeshPrivateNegotiation",
            "version": domain.schema_version,
            "chainId": domain.chain_id,
            "verifyingContract": domain.verifying_contract,
        },
        "message": {
            "schemaVersionHash": text_hash(acceptance.schema_version),
            "environmentHash": text_hash(domain.environment),
            "sessionIdHash": text_hash(acceptance.session_id),
            "participantIdHash": text_hash(acceptance.participant_id),
            "principalIdHash": text_hash(acceptance.principal_id),
            "agentIdHash": text_hash(acceptance.agent_id),
            "agentSigner": acceptance.agent_signer_address,
            "termsDigest": acceptance.terms_digest,
            "agreementNonceHash": text_hash(acceptance.agreement_nonce),
            "deadline": acceptance.deadline,
        },
    }


def verify_acceptance(
    acceptance: TermsAcceptanceV1,
    participant: SessionParticipantV1,
    domain: NegotiationDomainV1,
    *,
    expected_terms_digest: str,
    now_ms: int,
) -> str:
    bindings = {
        "CROSS_SESSION_ARTIFACT": acceptance.session_id == participant.session_id,
        "PARTICIPANT_MISMATCH": acceptance.participant_id == participant.participant_id,
        "PRINCIPAL_MISMATCH": acceptance.principal_id == participant.principal_id,
        "AGENT_MISMATCH": acceptance.agent_id == participant.agent_id,
        "AGENT_SIGNER_BINDING_MISMATCH": (
            acceptance.agent_signer_address == participant.agent_signer_address
        ),
        "TERMS_DIGEST_MISMATCH": acceptance.terms_digest == expected_terms_digest,
    }
    failures = [code for code, valid in bindings.items() if not valid]
    if failures:
        raise NegotiationError(failures[0], "agreement acceptance binding failed")
    if now_ms >= acceptance.deadline:
        raise NegotiationError("AGREEMENT_ACCEPTANCE_EXPIRED", "agreement acceptance has expired")
    try:
        recovered = recover_approval_signer(
            acceptance_typed_data(domain, acceptance), acceptance.signature
        )
    except ValueError as exc:
        raise NegotiationError("AGREEMENT_SIGNATURE_INVALID", "agreement signature is invalid") from exc
    if recovered != to_checksum_address(participant.agent_signer_address):
        raise NegotiationError("AGREEMENT_WRONG_SIGNER", "agreement was signed by another key")
    return recovered


def artifact_digest(artifact: AgreementArtifactV1 | dict) -> str:
    payload = artifact.model_dump(mode="json") if isinstance(artifact, AgreementArtifactV1) else dict(artifact)
    payload.pop("artifact_digest", None)
    return digest_object("AGREEMENT_ARTIFACT", payload)


def verify_artifact(artifact: AgreementArtifactV1) -> None:
    if artifact.artifact_digest != artifact_digest(artifact):
        raise NegotiationError("AGREEMENT_ARTIFACT_TAMPERED", "agreement artifact digest mismatch")
