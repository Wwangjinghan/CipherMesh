from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def canonical_json(value: Any) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_digest(value: Any) -> str:
    """SHA-256 engineering integrity/content address, not Poseidon/ZK/signature."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def require_aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return value


def contains_forbidden_reasoning(value: Any) -> bool:
    forbidden = {"chain_of_thought", "hidden_reasoning", "reasoning_trace", "private_prompt"}
    if isinstance(value, dict):
        return bool(forbidden.intersection(k.lower() for k in value)) or any(
            contains_forbidden_reasoning(v) for v in value.values()
        )
    if isinstance(value, list):
        return any(contains_forbidden_reasoning(v) for v in value)
    return False
