"""Canonical public data used by the testnet settlement authorization."""

from __future__ import annotations

import json
from typing import Any, Literal

from eth_account.messages import encode_typed_data
from eth_utils import keccak, to_checksum_address
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


SETTLEMENT_PLAN_TYPE = "SettlementPlanV1"
MECHANISM_VERSION = "ciphermesh-netting-v1"


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def text_bytes32(value: str) -> str:
    return "0x" + keccak(text=value).hex()


class SettlementPlanV1(BaseModel):
    """Immutable plan. Integer amounts use token base units."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    settlement_id: str = Field(alias="settlementId")
    coordination_digest: str = Field(alias="coordinationDigest")
    buyer: str
    seller: str
    base_token: str = Field(alias="baseToken")
    quote_token: str = Field(alias="quoteToken")
    base_amount: int = Field(alias="baseAmount", gt=0)
    quote_amount: int = Field(alias="quoteAmount", gt=0)
    residual_base_amount: int = Field(alias="residualBaseAmount", ge=0)
    deadline: int = Field(gt=0)
    buyer_nonce: int = Field(alias="buyerNonce", ge=0)
    seller_nonce: int = Field(alias="sellerNonce", ge=0)
    mechanism_version: str = Field(alias="mechanismVersion")

    @field_validator("settlement_id", "coordination_digest", "mechanism_version")
    @classmethod
    def bytes32_hex(cls, value: str) -> str:
        if not isinstance(value, str) or not value.startswith("0x") or len(value) != 66:
            raise ValueError("value must be a 0x-prefixed bytes32")
        bytes.fromhex(value[2:])
        return value.lower()

    @field_validator("buyer", "seller", "base_token", "quote_token")
    @classmethod
    def checksum_address(cls, value: str) -> str:
        return to_checksum_address(value)

    @model_validator(mode="after")
    def distinct_participants_and_assets(self) -> "SettlementPlanV1":
        if self.buyer == self.seller:
            raise ValueError("buyer and seller must differ")
        if self.base_token == self.quote_token:
            raise ValueError("base and quote token must differ")
        return self

    def message(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True)


class SignatureAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["BUYER", "SELLER"]
    signature: str

    @field_validator("signature")
    @classmethod
    def strict_signature_shape(cls, value: str) -> str:
        if not value.startswith("0x") or len(value) != 132:
            raise ValueError("signature must be a 0x-prefixed 65-byte value")
        bytes.fromhex(value[2:])
        return value


def build_settlement_typed_data(
    plan: SettlementPlanV1, *, chain_id: int, verifying_contract: str,
) -> dict[str, Any]:
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            SETTLEMENT_PLAN_TYPE: [
                {"name": "settlementId", "type": "bytes32"},
                {"name": "coordinationDigest", "type": "bytes32"},
                {"name": "buyer", "type": "address"},
                {"name": "seller", "type": "address"},
                {"name": "baseToken", "type": "address"},
                {"name": "quoteToken", "type": "address"},
                {"name": "baseAmount", "type": "uint256"},
                {"name": "quoteAmount", "type": "uint256"},
                {"name": "residualBaseAmount", "type": "uint256"},
                {"name": "deadline", "type": "uint256"},
                {"name": "buyerNonce", "type": "uint256"},
                {"name": "sellerNonce", "type": "uint256"},
                {"name": "mechanismVersion", "type": "bytes32"},
            ],
        },
        "primaryType": SETTLEMENT_PLAN_TYPE,
        "domain": {
            "name": "CipherMeshTestnetSettlement",
            "version": "1",
            "chainId": chain_id,
            "verifyingContract": to_checksum_address(verifying_contract),
        },
        "message": plan.message(),
    }


def typed_data_digest(typed_data: dict[str, Any]) -> str:
    encoded = encode_typed_data(full_message=typed_data)
    return "0x" + keccak(b"\x19" + encoded.version + encoded.header + encoded.body).hex()
