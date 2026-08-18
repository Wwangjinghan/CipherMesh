"""Salted application-layer intent commitment for P1-A."""

from __future__ import annotations

import secrets

from eth_utils import keccak

from .encoding import CanonicalIntentV1


INTENT_COMMITMENT_SCHEME = "KECCAK256_SALTED_CANONICAL_INTENT_V1"
_DOMAIN_PREFIX = b"CIPHERMESH::INTENT_AUTHORIZATION_COMMITMENT::V1\x00"


def new_secret32() -> bytes:
    return secrets.token_bytes(32)


def bytes32_from_hex(value: str, *, field: str) -> bytes:
    if not isinstance(value, str) or not value.startswith("0x") or len(value) != 66:
        raise ValueError(f"{field} must be a 0x-prefixed 32-byte value")
    try:
        result = bytes.fromhex(value[2:])
    except ValueError as exc:
        raise ValueError(f"{field} is not valid hexadecimal") from exc
    if len(result) != 32:
        raise ValueError(f"{field} must contain exactly 32 bytes")
    return result


def hex32(value: bytes) -> str:
    if len(value) != 32:
        raise ValueError("value must contain exactly 32 bytes")
    return "0x" + value.hex()


def intent_commitment(intent: CanonicalIntentV1, salt: bytes | str) -> str:
    salt_bytes = bytes32_from_hex(salt, field="commitment_salt") if isinstance(salt, str) else salt
    if len(salt_bytes) != 32:
        raise ValueError("commitment_salt must contain exactly 32 bytes")
    canonical = intent.canonical_bytes()
    encoded = _DOMAIN_PREFIX + len(canonical).to_bytes(8, "big") + canonical + salt_bytes
    return hex32(keccak(encoded))
