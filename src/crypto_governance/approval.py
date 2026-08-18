"""Authoritative construction helpers shared by server and local signer CLI."""

from __future__ import annotations

import json
from datetime import timezone
from typing import Any

from eth_utils import to_checksum_address

from src.agent_runtime.models import ApprovalRequest

from .commitments import INTENT_COMMITMENT_SCHEME, hex32, intent_commitment, new_secret32
from .encoding import CANONICAL_INTENT_VERSION, CanonicalIntentV1
from .signatures import (
    SIGNATURE_SCHEME, approval_message, build_approval_typed_data,
    signature_domain,
)


def deployment_domain(project_id: str, deployment_id: str, environment: str) -> str:
    return f"{project_id}:{deployment_id}:{environment}"


def digest_bytes32(value: str, *, field: str) -> str:
    raw = value[2:] if value.startswith("0x") else value
    if len(raw) != 64:
        raise ValueError(f"{field} must contain exactly 32 bytes")
    try:
        bytes.fromhex(raw)
    except ValueError as exc:
        raise ValueError(f"{field} is not valid hexadecimal") from exc
    return "0x" + raw.lower()


def canonical_intent_from_approval(request: ApprovalRequest) -> CanonicalIntentV1:
    if request.signature_domain is None:
        raise ValueError("signed approval has no deployment domain")
    stored_domain = json.loads(request.signature_domain)
    return CanonicalIntentV1(
        deployment_domain=stored_domain["deploymentDomain"],
        approval_request_id=request.approval_request_id,
        principal_id=request.originating_principal_id,
        required_approver_id=request.required_approver_id,
        agent_id=request.agent_id,
        task_id=request.task_id,
        intent_id=request.intent_id,
        asset=request.symbol,
        side=request.side,
        quantity=request.quantity,
        limit_price=request.limit_price,
        intent_version=request.intent_version,
        policy_version=request.policy_version,
        constraint_digest=request.constraint_digest,
        approval_digest=request.approval_digest,
        expiry_unix_seconds=int(request.expires_at.timestamp()),
    )


def prepare_signed_approval(
    request: ApprovalRequest,
    *,
    expected_signer_address: str,
    expected_key_version: int,
    project_id: str,
    deployment_id: str,
    environment: str,
    chain_id: int,
) -> ApprovalRequest:
    salt = hex32(new_secret32())
    nonce = hex32(new_secret32())
    eip_domain = signature_domain(
        project_id=project_id,
        deployment_id=deployment_id,
        environment=environment,
        chain_id=chain_id,
    )
    stored_domain = {
        **eip_domain,
        "projectId": project_id,
        "deploymentId": deployment_id,
        "environment": environment,
        "deploymentDomain": deployment_domain(project_id, deployment_id, environment),
    }
    values = request.model_dump(mode="python")
    values.update({
        "signature_mode": "EIP712_V1",
        "canonical_intent_version": CANONICAL_INTENT_VERSION,
        "intent_commitment_scheme": INTENT_COMMITMENT_SCHEME,
        "intent_commitment": "0x" + "00" * 32,
        "commitment_salt": salt,
        "signature_domain": json.dumps(stored_domain, sort_keys=True, separators=(",", ":")),
        "authorization_nonce": nonce,
        "signature_deadline": request.expires_at,
        "signature_scheme": SIGNATURE_SCHEME,
        "expected_signer_address": to_checksum_address(expected_signer_address),
        "expected_key_version": expected_key_version,
    })
    candidate = ApprovalRequest.model_validate(values)
    canonical = canonical_intent_from_approval(candidate)
    values["intent_commitment"] = intent_commitment(canonical, salt)
    return ApprovalRequest.model_validate(values)


def typed_data_from_approval(request: ApprovalRequest, decision: str) -> dict[str, Any]:
    if request.signature_mode.value != "EIP712_V1":
        raise ValueError("approval does not use EIP-712")
    stored = json.loads(request.signature_domain or "{}")
    eip_domain = {
        "name": stored["name"],
        "version": stored["version"],
        "chainId": stored["chainId"],
        "salt": stored["salt"],
    }
    message = approval_message(
        approval_request_id=request.approval_request_id,
        principal_id=request.originating_principal_id,
        approver_id=request.required_approver_id,
        intent_commitment_value=request.intent_commitment or "",
        constraint_digest=digest_bytes32(request.constraint_digest, field="constraint_digest"),
        approval_digest=digest_bytes32(request.approval_digest, field="approval_digest"),
        policy_version=request.policy_version,
        authorization_nonce=request.authorization_nonce or "",
        deadline_unix_seconds=int((request.signature_deadline or request.expires_at).timestamp()),
        decision=decision,
    )
    return build_approval_typed_data(eip_domain, message)


def signing_package(request: ApprovalRequest) -> dict[str, Any]:
    canonical = canonical_intent_from_approval(request)
    recomputed = intent_commitment(canonical, request.commitment_salt or "")
    if recomputed != request.intent_commitment:
        raise ValueError("persisted intent commitment does not match authoritative state")
    return {
        "approval_request_id": request.approval_request_id,
        "approval_version": request.version,
        "summary": {
            "principal": request.originating_principal_id,
            "approver": request.required_approver_id,
            "asset": request.symbol,
            "side": request.side,
            "quantity": str(request.quantity),
            "limit_price": str(request.limit_price),
            "expiry": request.expires_at.astimezone(timezone.utc).isoformat(),
        },
        "canonical_schema_version": request.canonical_intent_version,
        "canonical_intent": canonical.canonical_dict(),
        "commitment_scheme": request.intent_commitment_scheme,
        "intent_commitment": request.intent_commitment,
        "commitment_salt": request.commitment_salt,
        "eip712": {
            "approve": typed_data_from_approval(request, "APPROVED"),
            "reject": typed_data_from_approval(request, "REJECTED"),
        },
        "authorization_nonce": request.authorization_nonce,
        "deadline_unix_seconds": int((request.signature_deadline or request.expires_at).timestamp()),
        "expected_signer_address": request.expected_signer_address,
        "key_version": request.expected_key_version,
        "disclosure_label": "LOCAL DEMO SIGNER — NO PRODUCTION KEY CUSTODY",
    }
