"""EIP-712 encoding and strict secp256k1 signer recovery."""

from __future__ import annotations

from typing import Any

from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys.constants import SECPK1_N
from eth_utils import keccak, to_checksum_address
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .commitments import bytes32_from_hex, hex32


SIGNATURE_SCHEME = "EIP712_V1"
APPROVAL_TYPED_DATA_NAME = "CipherMeshApprovalV1"


class ApprovalSignatureEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scheme: str = SIGNATURE_SCHEME
    signature: str
    key_version: int = Field(ge=1)

    @field_validator("scheme")
    @classmethod
    def scheme_v1(cls, value: str) -> str:
        if value != SIGNATURE_SCHEME:
            raise ValueError("unsupported signature scheme")
        return value


def _length_prefixed_ascii(value: str) -> bytes:
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("domain values must be ASCII") from exc
    if not encoded or len(encoded) > 255:
        raise ValueError("domain value length is invalid")
    return len(encoded).to_bytes(1, "big") + encoded


def deployment_salt(project_id: str, deployment_id: str, environment: str) -> str:
    material = b"CIPHERMESH::EIP712_DEPLOYMENT::V1\x00" + b"".join(
        _length_prefixed_ascii(item)
        for item in (project_id, deployment_id, environment)
    )
    return hex32(keccak(material))


def text_hash(value: str) -> str:
    try:
        encoded = value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("signed identifiers must be ASCII") from exc
    return hex32(keccak(encoded))


def signature_domain(
    *, project_id: str, deployment_id: str, environment: str, chain_id: int,
) -> dict[str, Any]:
    if not 0 <= chain_id <= 2**256 - 1:
        raise ValueError("chain_id is out of range")
    return {
        "name": "CipherMesh",
        "version": "1",
        "chainId": chain_id,
        "salt": deployment_salt(project_id, deployment_id, environment),
    }


def approval_message(
    *, approval_request_id: str, principal_id: str, approver_id: str,
    intent_commitment_value: str, constraint_digest: str,
    approval_digest: str, policy_version: str, authorization_nonce: str,
    deadline_unix_seconds: int, decision: str,
) -> dict[str, Any]:
    decision_code = {"APPROVED": 1, "REJECTED": 2}.get(decision)
    if decision_code is None:
        raise ValueError("decision must be APPROVED or REJECTED")
    if not 0 <= deadline_unix_seconds <= 2**64 - 1:
        raise ValueError("deadline is out of range")
    for field, value in {
        "intent_commitment": intent_commitment_value,
        "constraint_digest": constraint_digest,
        "approval_digest": approval_digest,
        "authorization_nonce": authorization_nonce,
    }.items():
        bytes32_from_hex(value, field=field)
    return {
        "schemaVersion": 1,
        "approvalRequestIdHash": text_hash(approval_request_id),
        "principalIdHash": text_hash(principal_id),
        "approverIdHash": text_hash(approver_id),
        "intentCommitment": intent_commitment_value,
        "constraintDigest": constraint_digest,
        "approvalDigest": approval_digest,
        "policyVersionHash": text_hash(policy_version),
        "authorizationNonce": authorization_nonce,
        "deadlineUnixSeconds": deadline_unix_seconds,
        "decision": decision_code,
    }


def build_approval_typed_data(domain: dict[str, Any], message: dict[str, Any]) -> dict[str, Any]:
    expected_domain = {"name", "version", "chainId", "salt"}
    if set(domain) != expected_domain:
        raise ValueError("EIP-712 domain field set is invalid")
    bytes32_from_hex(str(domain["salt"]), field="domain.salt")
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "salt", "type": "bytes32"},
            ],
            APPROVAL_TYPED_DATA_NAME: [
                {"name": "schemaVersion", "type": "uint16"},
                {"name": "approvalRequestIdHash", "type": "bytes32"},
                {"name": "principalIdHash", "type": "bytes32"},
                {"name": "approverIdHash", "type": "bytes32"},
                {"name": "intentCommitment", "type": "bytes32"},
                {"name": "constraintDigest", "type": "bytes32"},
                {"name": "approvalDigest", "type": "bytes32"},
                {"name": "policyVersionHash", "type": "bytes32"},
                {"name": "authorizationNonce", "type": "bytes32"},
                {"name": "deadlineUnixSeconds", "type": "uint64"},
                {"name": "decision", "type": "uint8"},
            ],
        },
        "primaryType": APPROVAL_TYPED_DATA_NAME,
        "domain": dict(domain),
        "message": dict(message),
    }


def _signature_bytes(signature: str) -> bytes:
    if not isinstance(signature, str) or not signature.startswith("0x") or len(signature) != 132:
        raise ValueError("signature must be a 0x-prefixed 65-byte value")
    try:
        raw = bytes.fromhex(signature[2:])
    except ValueError as exc:
        raise ValueError("signature is not valid hexadecimal") from exc
    r = int.from_bytes(raw[:32], "big")
    s = int.from_bytes(raw[32:64], "big")
    v = raw[64]
    if not (1 <= r < SECPK1_N) or not (1 <= s <= SECPK1_N // 2) or v not in {27, 28}:
        raise ValueError("signature is non-canonical")
    return raw


def recover_approval_signer(typed_data: dict[str, Any], signature: str) -> str:
    raw = _signature_bytes(signature)
    try:
        recovered = Account.recover_message(
            encode_typed_data(full_message=typed_data), signature=raw
        )
    except Exception as exc:
        raise ValueError("signature recovery failed") from exc
    return to_checksum_address(recovered)


def signature_digest(signature: str) -> str:
    return hex32(keccak(_signature_bytes(signature)))
