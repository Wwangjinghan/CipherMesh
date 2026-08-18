"""Strict, versioned encoding for the exact intent an operator authorises.

This deliberately does not reuse the generic artifact JSON digest as a signing
specification.  The field set and scalar representations are frozen here and
covered by golden vectors.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, field_validator


CANONICAL_INTENT_DOMAIN = "CIPHERMESH_INTENT_AUTHORIZATION"
CANONICAL_INTENT_VERSION = "1"
_ASCII_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_DECIMAL_INPUT = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")


def canonical_decimal(value: str | Decimal) -> str:
    """Return a non-exponent canonical decimal without rounding."""
    raw = str(value)
    if not _DECIMAL_INPUT.fullmatch(raw):
        raise ValueError("decimal must be unsigned, non-exponent notation")
    try:
        parsed = Decimal(raw)
    except InvalidOperation as exc:  # pragma: no cover - regex rejects first
        raise ValueError("invalid decimal") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError("decimal must be finite and greater than zero")
    whole, _, fraction = format(parsed, "f").partition(".")
    fraction = fraction.rstrip("0")
    return whole if not fraction else f"{whole}.{fraction}"


class CanonicalIntentV1(BaseModel):
    """Closed schema constructed only from authoritative persisted state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    domain: str = CANONICAL_INTENT_DOMAIN
    schema_version: str = CANONICAL_INTENT_VERSION
    deployment_domain: str
    approval_request_id: str
    principal_id: str
    required_approver_id: str
    agent_id: str
    task_id: str
    intent_id: str
    asset: str
    side: str
    quantity: str
    limit_price: str
    intent_version: str
    policy_version: str
    constraint_digest: str
    approval_digest: str
    expiry_unix_seconds: int = Field(ge=0, le=2**64 - 1)

    @field_validator(
        "domain", "schema_version", "deployment_domain",
        "approval_request_id", "principal_id", "required_approver_id",
        "agent_id", "task_id", "intent_id", "asset", "intent_version",
        "policy_version", "constraint_digest", "approval_digest",
    )
    @classmethod
    def ascii_token(cls, value: str) -> str:
        if not _ASCII_TOKEN.fullmatch(value):
            raise ValueError("value must use the restricted ASCII token alphabet")
        return value

    @field_validator("domain")
    @classmethod
    def fixed_domain(cls, value: str) -> str:
        if value != CANONICAL_INTENT_DOMAIN:
            raise ValueError("unsupported canonical intent domain")
        return value

    @field_validator("schema_version")
    @classmethod
    def fixed_version(cls, value: str) -> str:
        if value != CANONICAL_INTENT_VERSION:
            raise ValueError("unsupported canonical intent version")
        return value

    @field_validator("side")
    @classmethod
    def canonical_side(cls, value: str) -> str:
        if value not in {"BUY", "SELL"}:
            raise ValueError("side must be BUY or SELL")
        return value

    @field_validator("quantity", "limit_price", mode="before")
    @classmethod
    def decimal_string(cls, value: object) -> str:
        if isinstance(value, float):
            raise ValueError("float is forbidden in signed canonical encoding")
        if not isinstance(value, (str, Decimal)):
            raise ValueError("decimal must come from a string or Decimal")
        return canonical_decimal(value)

    def canonical_dict(self) -> dict[str, str | int]:
        return self.model_dump(mode="python")

    def canonical_bytes(self) -> bytes:
        return json.dumps(
            self.canonical_dict(),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
