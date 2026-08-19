"""Independent EIP-712 authority chain for the P2-B2 simulation path.

These types do not reuse the P1-A Approval domain or primary type. Signatures
are produced by deterministic fixture keys only; no production custody exists.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from eth_utils import keccak, to_checksum_address
from pydantic import Field, field_validator, model_validator

from src.crypto_governance.commitments import bytes32_from_hex, hex32
from src.crypto_governance.signatures import (
    SIGNATURE_SCHEME,
    recover_approval_signer,
    signature_digest,
    text_hash,
)

from .digest import canonical_json_bytes
from .models import ClosedModel, strict_decimal
from .oracle import OraclePolicyV1
from .protocol import DelegationMandateV1


MANDATE_EIP712_NAME = "CipherMeshDelegationMandate"
MANDATE_EIP712_VERSION = "1"
MANDATE_EIP712_PRIMARY_TYPE = "CipherMeshDelegationMandateV1"
INTENT_EIP712_NAME = "CipherMeshAgentIntent"
INTENT_EIP712_VERSION = "1"
INTENT_EIP712_PRIMARY_TYPE = "CipherMeshAgentIntentV1"
_DECIMAL_SCALE = Decimal("100000000")
_AUTHORITY_DIGEST_PREFIX = b"CIPHERMESH::SIGNED_MANDATE_AUTHORITY::V1\x00"
_INTENT_ENVELOPE_DIGEST_PREFIX = b"CIPHERMESH::SIGNED_INTENT_ENVELOPE::V1\x00"


def _address(value: str, *, field: str) -> str:
    try:
        return to_checksum_address(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid EVM address") from exc


def _scaled_uint(value: Decimal, *, field: str) -> int:
    scaled = value * _DECIMAL_SCALE
    integral = scaled.to_integral_value()
    if scaled != integral:
        raise ValueError(f"{field} supports at most 8 decimal places")
    result = int(integral)
    if not 0 <= result <= 2**256 - 1:
        raise ValueError(f"{field} scaled integer is out of range")
    return result


class MandateEIP712Domain(ClosedModel):
    name: Literal["CipherMeshDelegationMandate"] = MANDATE_EIP712_NAME
    version: Literal["1"] = MANDATE_EIP712_VERSION
    chain_id: int = Field(ge=0, le=2**256 - 1)
    verifying_contract: str

    @field_validator("verifying_contract")
    @classmethod
    def contract_address(cls, value: str) -> str:
        return _address(value, field="verifying_contract")

    def eip712_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "chainId": self.chain_id,
            "verifyingContract": self.verifying_contract,
        }


class IntentEIP712Domain(ClosedModel):
    name: Literal["CipherMeshAgentIntent"] = INTENT_EIP712_NAME
    version: Literal["1"] = INTENT_EIP712_VERSION
    chain_id: int = Field(ge=0, le=2**256 - 1)
    verifying_contract: str

    @field_validator("verifying_contract")
    @classmethod
    def contract_address(cls, value: str) -> str:
        return _address(value, field="verifying_contract")

    def eip712_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "chainId": self.chain_id,
            "verifyingContract": self.verifying_contract,
        }


class MandateSignatureEnvelope(ClosedModel):
    scheme: Literal["EIP712_V1"] = SIGNATURE_SCHEME
    signature: str
    key_version: int = Field(ge=1)

    @field_validator("signature")
    @classmethod
    def canonical_signature(cls, value: str) -> str:
        signature_digest(value)
        return value


class IntentSignatureEnvelope(ClosedModel):
    scheme: Literal["EIP712_V1"] = SIGNATURE_SCHEME
    signature: str
    key_version: int = Field(ge=1)

    @field_validator("signature")
    @classmethod
    def canonical_signature(cls, value: str) -> str:
        signature_digest(value)
        return value


class SignedDelegationMandateV1(ClosedModel):
    mandate: DelegationMandateV1
    oracle_policy: OraclePolicyV1
    principal_address: str
    authorized_agent_address: str
    domain: MandateEIP712Domain
    signature: MandateSignatureEnvelope

    @field_validator("principal_address", "authorized_agent_address")
    @classmethod
    def signer_addresses(cls, value: str, info) -> str:
        return _address(value, field=info.field_name)


class IntentEnvelopeV1(ClosedModel):
    schema_version: Literal["1"] = "1"
    proposal_id: str = Field(min_length=1, max_length=128)
    mandate_id: str = Field(min_length=1, max_length=128)
    mandate_digest: str
    principal_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    agent_address: str
    market_id: str = Field(min_length=1, max_length=128)
    settlement_domain: str = Field(min_length=1, max_length=128)
    round_id: str = Field(min_length=1, max_length=128)
    asset: str = Field(min_length=1, max_length=32)
    side: Literal["BUY", "SELL"]
    quantity: Decimal
    limit_price: Decimal
    allow_partial: bool
    fill_policy: Literal["PARTIAL_OK", "ALL_OR_NONE"]
    oracle_id: str = Field(min_length=1, max_length=128)
    oracle_epoch: int = Field(ge=0, le=2**63 - 1)
    oracle_snapshot_digest: str
    proposal_nonce: str = Field(min_length=1, max_length=128)
    round_nonce: str = Field(min_length=1, max_length=128)
    created_at: int = Field(ge=0, le=2**63 - 1)
    expires_at: int = Field(ge=0, le=2**63 - 1)

    @field_validator("agent_address")
    @classmethod
    def address_is_valid(cls, value: str) -> str:
        return _address(value, field="agent_address")

    @field_validator("mandate_digest", "oracle_snapshot_digest")
    @classmethod
    def digests_are_bytes32(cls, value: str, info) -> str:
        bytes32_from_hex(value, field=info.field_name)
        if value != value.lower():
            raise ValueError(f"{info.field_name} must be lowercase")
        return value

    @field_validator("quantity", "limit_price", mode="before")
    @classmethod
    def financial_values(cls, value: object, info) -> Decimal:
        parsed = strict_decimal(value, field=info.field_name, positive=True)
        _scaled_uint(parsed, field=info.field_name)
        return parsed

    @model_validator(mode="after")
    def policy_and_time_are_consistent(self) -> "IntentEnvelopeV1":
        if self.created_at >= self.expires_at:
            raise ValueError("intent created_at must be earlier than expires_at")
        if self.allow_partial != (self.fill_policy == "PARTIAL_OK"):
            raise ValueError("allow_partial must match fill_policy")
        return self


class SignedIntentEnvelopeV1(ClosedModel):
    intent: IntentEnvelopeV1
    domain: IntentEIP712Domain
    signature: IntentSignatureEnvelope


class AuthorityChainVerification(ClosedModel):
    mandate_signature_verified: bool
    intent_signature_verified: bool
    mandate_signer: str
    intent_signer: str
    mandate_digest_bound: bool


def _domain_type() -> list[dict[str, str]]:
    return [
        {"name": "name", "type": "string"},
        {"name": "version", "type": "string"},
        {"name": "chainId", "type": "uint256"},
        {"name": "verifyingContract", "type": "address"},
    ]


def mandate_eip712_message(
    mandate: DelegationMandateV1,
    oracle_policy: OraclePolicyV1,
    *,
    principal_address: str,
    authorized_agent_address: str,
) -> dict[str, Any]:
    side = {"BUY": 1, "SELL": 2}[mandate.side]
    fill_policy = {
        "ALLOW_PARTIAL": 1,
        "FILL_OR_KILL": 2,
        "PARTIAL_OK": 3,
        "ALL_OR_NONE": 4,
    }[mandate.fill_policy]
    return {
        "schemaVersion": int(mandate.schema_version),
        "mandateIdHash": text_hash(mandate.mandate_id),
        "principalIdHash": text_hash(mandate.principal_id),
        "principalAddress": _address(principal_address, field="principal_address"),
        "authorizedAgentIdHash": text_hash(mandate.authorized_agent_id),
        "authorizedAgentAddress": _address(authorized_agent_address, field="authorized_agent_address"),
        "marketIdHash": text_hash(mandate.market_id),
        "settlementDomainHash": text_hash(mandate.settlement_domain),
        "assetHash": text_hash(mandate.asset),
        "side": side,
        "maxTotalQuantityE8": _scaled_uint(mandate.max_total_quantity, field="max_total_quantity"),
        "limitPriceE8": _scaled_uint(mandate.limit_price, field="limit_price"),
        "maxExternalQuantityE8": _scaled_uint(mandate.max_external_quantity, field="max_external_quantity"),
        "minFillQuantityE8": _scaled_uint(mandate.min_fill_quantity, field="min_fill_quantity"),
        "fillPolicy": fill_policy,
        "validFrom": mandate.valid_from,
        "expiresAt": mandate.expires_at,
        "mandateNonceHash": text_hash(mandate.mandate_nonce),
        "maxOracleAgeSeconds": oracle_policy.max_oracle_age_seconds,
        "maxOracleDriftBps": oracle_policy.max_oracle_drift_bps,
        "allowedOracleIdHash": text_hash(oracle_policy.allowed_oracle_id),
        "quoteAssetHash": text_hash(oracle_policy.quote_asset),
    }


def build_mandate_typed_data(
    domain: MandateEIP712Domain,
    mandate: DelegationMandateV1,
    oracle_policy: OraclePolicyV1,
    *,
    principal_address: str,
    authorized_agent_address: str,
) -> dict[str, Any]:
    return {
        "types": {
            "EIP712Domain": _domain_type(),
            MANDATE_EIP712_PRIMARY_TYPE: [
                {"name": "schemaVersion", "type": "uint16"},
                {"name": "mandateIdHash", "type": "bytes32"},
                {"name": "principalIdHash", "type": "bytes32"},
                {"name": "principalAddress", "type": "address"},
                {"name": "authorizedAgentIdHash", "type": "bytes32"},
                {"name": "authorizedAgentAddress", "type": "address"},
                {"name": "marketIdHash", "type": "bytes32"},
                {"name": "settlementDomainHash", "type": "bytes32"},
                {"name": "assetHash", "type": "bytes32"},
                {"name": "side", "type": "uint8"},
                {"name": "maxTotalQuantityE8", "type": "uint256"},
                {"name": "limitPriceE8", "type": "uint256"},
                {"name": "maxExternalQuantityE8", "type": "uint256"},
                {"name": "minFillQuantityE8", "type": "uint256"},
                {"name": "fillPolicy", "type": "uint8"},
                {"name": "validFrom", "type": "uint64"},
                {"name": "expiresAt", "type": "uint64"},
                {"name": "mandateNonceHash", "type": "bytes32"},
                {"name": "maxOracleAgeSeconds", "type": "uint64"},
                {"name": "maxOracleDriftBps", "type": "uint32"},
                {"name": "allowedOracleIdHash", "type": "bytes32"},
                {"name": "quoteAssetHash", "type": "bytes32"},
            ],
        },
        "primaryType": MANDATE_EIP712_PRIMARY_TYPE,
        "domain": domain.eip712_dict(),
        "message": mandate_eip712_message(
            mandate,
            oracle_policy,
            principal_address=principal_address,
            authorized_agent_address=authorized_agent_address,
        ),
    }


def mandate_authority_digest(
    mandate: DelegationMandateV1,
    oracle_policy: OraclePolicyV1,
    *,
    principal_address: str,
    authorized_agent_address: str,
    domain: MandateEIP712Domain,
) -> str:
    payload = {
        "domain": domain.public_dict(),
        "message": mandate_eip712_message(
            mandate,
            oracle_policy,
            principal_address=principal_address,
            authorized_agent_address=authorized_agent_address,
        ),
    }
    canonical = canonical_json_bytes(payload)
    return hex32(keccak(_AUTHORITY_DIGEST_PREFIX + len(canonical).to_bytes(8, "big") + canonical))


def intent_eip712_message(intent: IntentEnvelopeV1) -> dict[str, Any]:
    return {
        "schemaVersion": int(intent.schema_version),
        "proposalIdHash": text_hash(intent.proposal_id),
        "mandateIdHash": text_hash(intent.mandate_id),
        "mandateDigest": intent.mandate_digest,
        "principalIdHash": text_hash(intent.principal_id),
        "agentIdHash": text_hash(intent.agent_id),
        "agentAddress": intent.agent_address,
        "marketIdHash": text_hash(intent.market_id),
        "settlementDomainHash": text_hash(intent.settlement_domain),
        "roundIdHash": text_hash(intent.round_id),
        "assetHash": text_hash(intent.asset),
        "side": {"BUY": 1, "SELL": 2}[intent.side],
        "quantityE8": _scaled_uint(intent.quantity, field="quantity"),
        "limitPriceE8": _scaled_uint(intent.limit_price, field="limit_price"),
        "allowPartial": intent.allow_partial,
        "fillPolicy": {"PARTIAL_OK": 1, "ALL_OR_NONE": 2}[intent.fill_policy],
        "oracleIdHash": text_hash(intent.oracle_id),
        "oracleEpoch": intent.oracle_epoch,
        "oracleSnapshotDigest": intent.oracle_snapshot_digest,
        "proposalNonceHash": text_hash(intent.proposal_nonce),
        "roundNonceHash": text_hash(intent.round_nonce),
        "createdAt": intent.created_at,
        "expiresAt": intent.expires_at,
    }


def build_intent_typed_data(
    domain: IntentEIP712Domain, intent: IntentEnvelopeV1,
) -> dict[str, Any]:
    return {
        "types": {
            "EIP712Domain": _domain_type(),
            INTENT_EIP712_PRIMARY_TYPE: [
                {"name": "schemaVersion", "type": "uint16"},
                {"name": "proposalIdHash", "type": "bytes32"},
                {"name": "mandateIdHash", "type": "bytes32"},
                {"name": "mandateDigest", "type": "bytes32"},
                {"name": "principalIdHash", "type": "bytes32"},
                {"name": "agentIdHash", "type": "bytes32"},
                {"name": "agentAddress", "type": "address"},
                {"name": "marketIdHash", "type": "bytes32"},
                {"name": "settlementDomainHash", "type": "bytes32"},
                {"name": "roundIdHash", "type": "bytes32"},
                {"name": "assetHash", "type": "bytes32"},
                {"name": "side", "type": "uint8"},
                {"name": "quantityE8", "type": "uint256"},
                {"name": "limitPriceE8", "type": "uint256"},
                {"name": "allowPartial", "type": "bool"},
                {"name": "fillPolicy", "type": "uint8"},
                {"name": "oracleIdHash", "type": "bytes32"},
                {"name": "oracleEpoch", "type": "uint64"},
                {"name": "oracleSnapshotDigest", "type": "bytes32"},
                {"name": "proposalNonceHash", "type": "bytes32"},
                {"name": "roundNonceHash", "type": "bytes32"},
                {"name": "createdAt", "type": "uint64"},
                {"name": "expiresAt", "type": "uint64"},
            ],
        },
        "primaryType": INTENT_EIP712_PRIMARY_TYPE,
        "domain": domain.eip712_dict(),
        "message": intent_eip712_message(intent),
    }


def intent_envelope_digest(
    intent: IntentEnvelopeV1,
    domain: IntentEIP712Domain,
) -> str:
    """Return a deterministic display/audit digest for the signed intent payload.

    This digest is not a nonce and grants no authority. The EIP-712 signature
    remains the authority proof; this value gives the arena a stable reference
    without exposing fixture key material or duplicating message construction.
    """
    payload = {
        "domain": domain.public_dict(),
        "message": intent_eip712_message(intent),
    }
    canonical = canonical_json_bytes(payload)
    return hex32(
        keccak(
            _INTENT_ENVELOPE_DIGEST_PREFIX
            + len(canonical).to_bytes(8, "big")
            + canonical
        )
    )


def verify_signed_mandate(
    signed: SignedDelegationMandateV1,
    *,
    validation_time: int,
    expected_principal_address: str,
    expected_domain: MandateEIP712Domain,
) -> str:
    if signed.domain != expected_domain:
        raise ValueError("MANDATE_EIP712_DOMAIN_MISMATCH")
    if not signed.mandate.valid_from <= validation_time < signed.mandate.expires_at:
        raise ValueError("MANDATE_NOT_ACTIVE")
    expected = _address(expected_principal_address, field="expected_principal_address")
    if signed.principal_address != expected:
        raise ValueError("PRINCIPAL_KEY_BINDING_MISMATCH")
    typed = build_mandate_typed_data(
        signed.domain,
        signed.mandate,
        signed.oracle_policy,
        principal_address=signed.principal_address,
        authorized_agent_address=signed.authorized_agent_address,
    )
    recovered = recover_approval_signer(typed, signed.signature.signature)
    if recovered != signed.principal_address:
        raise ValueError("MANDATE_SIGNER_MISMATCH")
    return recovered


def verify_authority_chain(
    signed_mandate: SignedDelegationMandateV1,
    signed_intent: SignedIntentEnvelopeV1,
    *,
    validation_time: int,
    expected_principal_address: str,
    expected_mandate_domain: MandateEIP712Domain,
    expected_intent_domain: IntentEIP712Domain,
) -> AuthorityChainVerification:
    mandate_signer = verify_signed_mandate(
        signed_mandate,
        validation_time=validation_time,
        expected_principal_address=expected_principal_address,
        expected_domain=expected_mandate_domain,
    )
    if signed_intent.domain != expected_intent_domain:
        raise ValueError("INTENT_EIP712_DOMAIN_MISMATCH")
    intent = signed_intent.intent
    mandate = signed_mandate.mandate
    authority_digest = mandate_authority_digest(
        mandate,
        signed_mandate.oracle_policy,
        principal_address=signed_mandate.principal_address,
        authorized_agent_address=signed_mandate.authorized_agent_address,
        domain=signed_mandate.domain,
    )
    bindings = {
        "MANDATE_DIGEST_MISMATCH": intent.mandate_digest == authority_digest,
        "MANDATE_ID_MISMATCH": intent.mandate_id == mandate.mandate_id,
        "PRINCIPAL_MISMATCH": intent.principal_id == mandate.principal_id,
        "AGENT_ID_MISMATCH": intent.agent_id == mandate.authorized_agent_id,
        "AGENT_ADDRESS_MISMATCH": intent.agent_address == signed_mandate.authorized_agent_address,
        "MARKET_MISMATCH": intent.market_id == mandate.market_id,
        "SETTLEMENT_DOMAIN_MISMATCH": intent.settlement_domain == mandate.settlement_domain,
        "ASSET_MISMATCH": intent.asset == mandate.asset,
        "SIDE_MISMATCH": intent.side == mandate.side,
        "FILL_POLICY_MISMATCH": intent.fill_policy == mandate.fill_policy,
        "ORACLE_ID_MISMATCH": intent.oracle_id == signed_mandate.oracle_policy.allowed_oracle_id,
    }
    failures = [code for code, valid in bindings.items() if not valid]
    if failures:
        raise ValueError(",".join(failures))
    if intent.quantity > mandate.max_total_quantity:
        raise ValueError("MANDATE_QUANTITY_EXCEEDED")
    if intent.side == "BUY" and intent.limit_price > mandate.limit_price:
        raise ValueError("BUY_LIMIT_PRICE_EXCEEDED")
    if intent.side == "SELL" and intent.limit_price < mandate.limit_price:
        raise ValueError("SELL_LIMIT_PRICE_NOT_MET")
    if not mandate.valid_from <= intent.created_at <= validation_time < intent.expires_at:
        raise ValueError("INTENT_NOT_ACTIVE")
    if intent.expires_at > mandate.expires_at:
        raise ValueError("INTENT_EXPIRY_EXCEEDS_MANDATE")
    typed = build_intent_typed_data(signed_intent.domain, intent)
    recovered = recover_approval_signer(typed, signed_intent.signature.signature)
    if recovered != signed_mandate.authorized_agent_address:
        raise ValueError("INTENT_SIGNER_NOT_AUTHORIZED")
    return AuthorityChainVerification(
        mandate_signature_verified=True,
        intent_signature_verified=True,
        mandate_signer=mandate_signer,
        intent_signer=recovered,
        mandate_digest_bound=True,
    )
