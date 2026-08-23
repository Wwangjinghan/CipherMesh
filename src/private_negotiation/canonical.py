"""Deterministic canonical encoding and domain-separated negotiation digests."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from enum import Enum
from typing import Any

from eth_utils import keccak
from pydantic import BaseModel


_HEX32 = re.compile(r"^0x[0-9a-f]{64}$")


def decimal_text(value: Decimal) -> str:
    if not value.is_finite():
        raise ValueError("decimal must be finite")
    if value == 0:
        return "0"
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def _normalise(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _normalise(value.model_dump(mode="python"))
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _normalise(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalise(item) for item in value]
    return value


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        _normalise(value),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def digest_object(kind: str, value: Any) -> str:
    canonical = canonical_json_bytes(value)
    prefix = f"CIPHERMESH::PRIVATE_NEGOTIATION::{kind}::V1\0".encode("ascii")
    return "0x" + keccak(prefix + len(canonical).to_bytes(8, "big") + canonical).hex()


def require_digest(value: str, *, field: str) -> str:
    if not _HEX32.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase 32-byte hex digest")
    return value

