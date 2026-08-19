"""Canonical application-layer protocol inputs for the P2-B1 safety sandbox.

The mandate digest defined here is an engineering binding only. It is not a
human signature, an EIP-712 approval, or a policy zero-knowledge proof.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any, Literal, Mapping

from eth_utils import keccak
from pydantic import Field, field_validator, model_validator

from src.crypto_governance.commitments import hex32

from .digest import canonical_json_bytes
from .models import ClosedModel, decimal_text, strict_decimal


MANDATE_SCHEMA_VERSION = "1"
MANDATE_DIGEST_DOMAIN = "CIPHERMESH_DELEGATION_MANDATE_V1"
MANDATE_DIGEST_NOTICE = "APPLICATION-LAYER MANDATE DIGEST"
_MANDATE_DOMAIN_PREFIX = MANDATE_DIGEST_DOMAIN.encode("ascii") + b"\x00"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ASSET = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")


def _identifier(value: str, *, field: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} contains unsupported characters")
    return value


class DelegationMandateV1(ClosedModel):
    """Immutable, unsigned resource boundary for one deterministic sandbox agent.

    For ``BUY``, ``limit_price`` is the maximum acceptable unit price. For
    ``SELL``, it is the minimum acceptable unit price.
    """

    schema_version: Literal["1"] = MANDATE_SCHEMA_VERSION
    mandate_id: str = Field(min_length=1, max_length=128)
    principal_id: str = Field(min_length=1, max_length=128)
    authorized_agent_id: str = Field(min_length=1, max_length=128)
    market_id: str = Field(min_length=1, max_length=128)
    settlement_domain: str = Field(min_length=1, max_length=128)
    asset: str = Field(min_length=1, max_length=32)
    side: Literal["BUY", "SELL"]
    max_total_quantity: Decimal
    limit_price: Decimal
    max_external_quantity: Decimal
    min_fill_quantity: Decimal
    fill_policy: Literal[
        "ALLOW_PARTIAL", "FILL_OR_KILL", "PARTIAL_OK", "ALL_OR_NONE"
    ]
    valid_from: int = Field(ge=0, le=2**63 - 1)
    expires_at: int = Field(ge=0, le=2**63 - 1)
    mandate_nonce: str = Field(min_length=1, max_length=128)

    @field_validator(
        "mandate_id", "principal_id", "authorized_agent_id", "market_id",
        "settlement_domain", "mandate_nonce",
    )
    @classmethod
    def identifiers_are_closed(cls, value: str, info) -> str:
        return _identifier(value, field=info.field_name)

    @field_validator("asset")
    @classmethod
    def asset_is_canonical(cls, value: str) -> str:
        if not _ASSET.fullmatch(value):
            raise ValueError("asset must use uppercase canonical notation")
        return value

    @field_validator("max_total_quantity", "limit_price", "min_fill_quantity", mode="before")
    @classmethod
    def positive_decimals(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name, positive=True)

    @field_validator("max_external_quantity", mode="before")
    @classmethod
    def external_quantity_is_nonnegative(cls, value: object) -> Decimal:
        return strict_decimal(value, field="max_external_quantity")

    @model_validator(mode="after")
    def boundaries_are_consistent(self) -> "DelegationMandateV1":
        if self.valid_from >= self.expires_at:
            raise ValueError("valid_from must be earlier than expires_at")
        if self.min_fill_quantity > self.max_total_quantity:
            raise ValueError("min_fill_quantity must not exceed max_total_quantity")
        if self.max_external_quantity > self.max_total_quantity:
            raise ValueError("max_external_quantity must not exceed max_total_quantity")
        if self.fill_policy == "FILL_OR_KILL" and self.min_fill_quantity != self.max_total_quantity:
            raise ValueError("FILL_OR_KILL requires min_fill_quantity == max_total_quantity")
        return self


class IntentReservationRequest(ClosedModel):
    """Canonical request to reserve one mandate's in-process quantity."""

    reservation_id: str = Field(min_length=1, max_length=128)
    mandate_id: str = Field(min_length=1, max_length=128)
    proposal_id: str = Field(min_length=1, max_length=128)
    round_id: str = Field(min_length=1, max_length=128)
    principal_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    asset: str = Field(min_length=1, max_length=32)
    side: Literal["BUY", "SELL"]
    quantity: Decimal
    proposal_nonce: str = Field(min_length=1, max_length=128)
    round_nonce: str = Field(min_length=1, max_length=128)
    expires_at: int = Field(ge=0, le=2**63 - 1)
    expected_ledger_version: int = Field(ge=0, le=2**63 - 1)

    @field_validator(
        "reservation_id", "mandate_id", "proposal_id", "round_id",
        "principal_id", "agent_id", "proposal_nonce", "round_nonce",
    )
    @classmethod
    def identifiers_are_closed(cls, value: str, info) -> str:
        return _identifier(value, field=info.field_name)

    @field_validator("asset")
    @classmethod
    def asset_is_canonical(cls, value: str) -> str:
        if not _ASSET.fullmatch(value):
            raise ValueError("asset must use uppercase canonical notation")
        return value

    @field_validator("quantity", mode="before")
    @classmethod
    def quantity_is_positive(cls, value: object) -> Decimal:
        return strict_decimal(value, field="quantity", positive=True)


_MANDATE_FIELD_ORDER = (
    "schema_version", "mandate_id", "principal_id", "authorized_agent_id",
    "market_id", "settlement_domain", "asset", "side", "max_total_quantity",
    "limit_price", "max_external_quantity", "min_fill_quantity", "fill_policy",
    "valid_from", "expires_at", "mandate_nonce",
)


def mandate_canonical_payload(
    value: DelegationMandateV1 | Mapping[str, Any],
) -> dict[str, Any]:
    mandate = (
        value if isinstance(value, DelegationMandateV1)
        else DelegationMandateV1.model_validate(dict(value))
    )
    raw = mandate.model_dump(mode="python")
    return {
        field: decimal_text(raw[field]) if isinstance(raw[field], Decimal) else raw[field]
        for field in _MANDATE_FIELD_ORDER
    }


def canonical_mandate_bytes(
    value: DelegationMandateV1 | Mapping[str, Any],
) -> bytes:
    return canonical_json_bytes(mandate_canonical_payload(value))


def mandate_digest(value: DelegationMandateV1 | Mapping[str, Any]) -> str:
    """Return a domain-separated application-layer digest, never a signature."""
    canonical = canonical_mandate_bytes(value)
    encoded = _MANDATE_DOMAIN_PREFIX + len(canonical).to_bytes(8, "big") + canonical
    return hex32(keccak(encoded))


def canonical_reservation_bytes(value: IntentReservationRequest) -> bytes:
    return canonical_json_bytes(value.public_dict())
