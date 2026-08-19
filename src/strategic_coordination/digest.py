"""Canonical engineering digests and application-layer Proposal commitments."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from eth_utils import keccak

from src.crypto_governance.commitments import bytes32_from_hex, hex32

from .models import AgentProposal, decimal_text, public_value


PROPOSAL_COMMITMENT_SCHEME = "KECCAK256_SALTED_SANDBOX_PROPOSAL_V1"
PROPOSAL_SCHEMA_VERSION = "1"
_DOMAIN_PREFIX = b"CIPHERMESH::STRATEGIC_SANDBOX_PROPOSAL::V1\x00"


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        public_value(value),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")


def engineering_digest(value: Any) -> str:
    """SHA-256 content address for deterministic audit/replay, not a signature."""
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def proposal_commitment_payload(value: AgentProposal | Mapping[str, Any]) -> dict[str, Any]:
    raw = value.model_dump(mode="python") if isinstance(value, AgentProposal) else dict(value)
    return {
        "schema_version": PROPOSAL_SCHEMA_VERSION,
        "round_id": raw["round_id"],
        "proposal_id": raw["proposal_id"],
        "mandate_id": raw["mandate_id"],
        "principal_id": raw["principal_id"],
        "agent_id": raw["agent_id"],
        "asset": raw["asset"],
        "side": raw["side"],
        "quantity": decimal_text(raw["quantity"]),
        "bid_or_ask_price": decimal_text(raw["bid_or_ask_price"]),
        "acceptable_partial_fill": raw["acceptable_partial_fill"],
        "reliability": decimal_text(raw["reliability"]),
        "reliability_fixture_version": raw["reliability_fixture_version"],
        "failure_cost_per_unit": decimal_text(raw["failure_cost_per_unit"]),
        "expires_at": raw["expires_at"],
    }


def proposal_commitment(
    value: AgentProposal | Mapping[str, Any],
    salt: str,
) -> str:
    """Bind one revealed Fixture Proposal to a caller-supplied bytes32 salt.

    This is an APPLICATION-LAYER COMMITMENT. It is NOT A ZERO-KNOWLEDGE PROOF
    and does not make matching private.
    """
    salt_bytes = bytes32_from_hex(salt, field="proposal_salt")
    canonical = canonical_json_bytes(proposal_commitment_payload(value))
    encoded = _DOMAIN_PREFIX + len(canonical).to_bytes(8, "big") + canonical + salt_bytes
    return hex32(keccak(encoded))


def mechanism_input_digest(
    *,
    round_id: str,
    mandates: Sequence[Any],
    proposals: Sequence[Any],
    market: Any,
    config: Any,
) -> str:
    return engineering_digest({
        "round_id": round_id,
        "mandates": sorted(
            (item.public_dict() for item in mandates), key=lambda item: item["mandate_id"]
        ),
        "proposals": sorted(
            (item.public_dict() for item in proposals), key=lambda item: item["proposal_id"]
        ),
        "market": market.public_dict(),
        "config": config.public_dict(),
    })
