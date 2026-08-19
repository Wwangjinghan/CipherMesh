"""Deterministic application-layer Oracle fixtures and P2-B2 validation."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from eth_utils import keccak
from pydantic import Field, field_validator, model_validator

from src.crypto_governance.commitments import bytes32_from_hex, hex32

from .digest import canonical_json_bytes
from .models import ClosedModel, decimal_text, strict_decimal


ORACLE_SNAPSHOT_DIGEST_DOMAIN = "CIPHERMESH_ORACLE_SNAPSHOT_V1"
_ORACLE_PREFIX = ORACLE_SNAPSHOT_DIGEST_DOMAIN.encode("ascii") + b"\x00"


class OraclePolicyV1(ClosedModel):
    schema_version: Literal["1"] = "1"
    allowed_oracle_id: str = Field(min_length=1, max_length=128)
    quote_asset: str = Field(min_length=1, max_length=32)
    max_oracle_age_seconds: int = Field(ge=0, le=2**32 - 1)
    max_oracle_drift_bps: int = Field(ge=0, le=10_000)


class OracleSnapshotV1(ClosedModel):
    schema_version: Literal["1"] = "1"
    oracle_id: str = Field(min_length=1, max_length=128)
    market_id: str = Field(min_length=1, max_length=128)
    asset: str = Field(min_length=1, max_length=32)
    quote_asset: str = Field(min_length=1, max_length=32)
    epoch: int = Field(ge=0, le=2**63 - 1)
    sequence: int = Field(ge=0, le=2**63 - 1)
    price: Decimal
    observed_at: int = Field(ge=0, le=2**63 - 1)
    valid_until: int = Field(ge=0, le=2**63 - 1)
    source_count: int = Field(ge=1, le=2**16 - 1)
    snapshot_digest: str

    @field_validator("price", mode="before")
    @classmethod
    def price_is_decimal(cls, value: object) -> Decimal:
        return strict_decimal(value, field="price", positive=True)

    @field_validator("snapshot_digest")
    @classmethod
    def digest_is_bytes32(cls, value: str) -> str:
        bytes32_from_hex(value, field="snapshot_digest")
        if value != value.lower():
            raise ValueError("snapshot_digest must be lowercase")
        return value

    @model_validator(mode="after")
    def time_window_is_ordered(self) -> "OracleSnapshotV1":
        if self.observed_at >= self.valid_until:
            raise ValueError("observed_at must be earlier than valid_until")
        return self


class OracleValidationResult(ClosedModel):
    accepted: bool
    coordination_epoch: int
    execution_epoch: int | None = None
    coordination_digest: str
    execution_digest: str | None = None
    drift_bps: Decimal | None = None


def oracle_snapshot_payload(snapshot: OracleSnapshotV1 | dict) -> dict:
    raw = (
        snapshot.model_dump(mode="python", exclude={"snapshot_digest"})
        if isinstance(snapshot, OracleSnapshotV1)
        else {key: value for key, value in snapshot.items() if key != "snapshot_digest"}
    )
    if "price" in raw:
        raw["price"] = decimal_text(
            strict_decimal(raw["price"], field="price", positive=True)
        )
    return raw


def oracle_snapshot_digest(snapshot: OracleSnapshotV1 | dict) -> str:
    canonical = canonical_json_bytes(oracle_snapshot_payload(snapshot))
    encoded = _ORACLE_PREFIX + len(canonical).to_bytes(8, "big") + canonical
    return hex32(keccak(encoded))


def create_oracle_snapshot(**values) -> OracleSnapshotV1:
    raw = dict(values)
    raw.pop("snapshot_digest", None)
    raw.setdefault("schema_version", "1")
    digest = oracle_snapshot_digest(raw)
    return OracleSnapshotV1(**raw, snapshot_digest=digest)


def validate_oracle_snapshot(
    snapshot: OracleSnapshotV1,
    policy: OraclePolicyV1,
    *,
    market_id: str,
    asset: str,
    validation_time: int,
) -> OracleValidationResult:
    if isinstance(validation_time, bool) or not isinstance(validation_time, int):
        raise ValueError("validation_time must be an explicit integer timestamp")
    identities = {
        "ORACLE_ID_MISMATCH": snapshot.oracle_id == policy.allowed_oracle_id,
        "ORACLE_MARKET_MISMATCH": snapshot.market_id == market_id,
        "ORACLE_ASSET_MISMATCH": snapshot.asset == asset,
        "ORACLE_QUOTE_ASSET_MISMATCH": snapshot.quote_asset == policy.quote_asset,
    }
    failures = [code for code, valid in identities.items() if not valid]
    if failures:
        raise ValueError(",".join(failures))
    if oracle_snapshot_digest(snapshot) != snapshot.snapshot_digest:
        raise ValueError("ORACLE_SNAPSHOT_DIGEST_MISMATCH")
    if snapshot.observed_at > validation_time:
        raise ValueError("ORACLE_OBSERVED_IN_FUTURE")
    if validation_time - snapshot.observed_at > policy.max_oracle_age_seconds:
        raise ValueError("ORACLE_SNAPSHOT_STALE")
    if validation_time >= snapshot.valid_until:
        raise ValueError("ORACLE_SNAPSHOT_EXPIRED")
    return OracleValidationResult(
        accepted=True,
        coordination_epoch=snapshot.epoch,
        coordination_digest=snapshot.snapshot_digest,
    )


def oracle_drift_bps(coordination_price: Decimal, execution_price: Decimal) -> Decimal:
    if coordination_price <= 0 or execution_price <= 0:
        raise ValueError("Oracle prices must be positive")
    return abs(execution_price - coordination_price) * Decimal("10000") / coordination_price


def validate_oracle_transition(
    coordination: OracleSnapshotV1,
    execution: OracleSnapshotV1,
    policy: OraclePolicyV1,
    *,
    market_id: str,
    asset: str,
    validation_time: int,
    expected_coordination_epoch: int,
    expected_coordination_digest: str,
) -> OracleValidationResult:
    validate_oracle_snapshot(
        coordination,
        policy,
        market_id=market_id,
        asset=asset,
        validation_time=validation_time,
    )
    validate_oracle_snapshot(
        execution,
        policy,
        market_id=market_id,
        asset=asset,
        validation_time=validation_time,
    )
    if coordination.epoch != expected_coordination_epoch:
        raise ValueError("INTENT_ORACLE_EPOCH_MISMATCH")
    if coordination.snapshot_digest != expected_coordination_digest:
        raise ValueError("INTENT_ORACLE_DIGEST_MISMATCH")
    if execution.epoch < coordination.epoch:
        raise ValueError("ORACLE_EPOCH_ROLLBACK")
    drift = oracle_drift_bps(coordination.price, execution.price)
    if drift > Decimal(policy.max_oracle_drift_bps):
        raise ValueError("ORACLE_PRICE_DRIFT_EXCEEDED")
    return OracleValidationResult(
        accepted=True,
        coordination_epoch=coordination.epoch,
        execution_epoch=execution.epoch,
        coordination_digest=coordination.snapshot_digest,
        execution_digest=execution.snapshot_digest,
        drift_bps=drift,
    )
