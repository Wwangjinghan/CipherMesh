"""Closed schemas for the P2-A mechanism sandbox.

These models are simulation inputs and results. ``SandboxMandate`` is not a
signed delegation mandate, and no model in this module grants execution
authority.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ZERO = Decimal("0")
ONE = Decimal("1")
_DECIMAL_INPUT = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_COMMITMENT = re.compile(r"^0x[0-9a-f]{64}$")


def strict_decimal(
    value: object,
    *,
    field: str,
    positive: bool = False,
    maximum: Decimal | None = None,
) -> Decimal:
    """Parse a non-exponent Decimal without accepting binary floats."""
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{field} must not use a binary float")
    if not isinstance(value, (str, Decimal)):
        raise ValueError(f"{field} must be supplied as a string or Decimal")
    raw = str(value)
    if not _DECIMAL_INPUT.fullmatch(raw):
        raise ValueError(f"{field} must use unsigned non-exponent decimal notation")
    try:
        parsed = Decimal(raw)
    except InvalidOperation as exc:  # pragma: no cover - regex rejects first
        raise ValueError(f"{field} is not a valid decimal") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be finite")
    if positive and parsed <= ZERO:
        raise ValueError(f"{field} must be greater than zero")
    if not positive and parsed < ZERO:
        raise ValueError(f"{field} must be non-negative")
    if maximum is not None and parsed > maximum:
        raise ValueError(f"{field} must be at most {decimal_text(maximum)}")
    return parsed


def decimal_text(value: Decimal) -> str:
    """Return a stable non-exponent Decimal representation, including zero."""
    if not value.is_finite():
        raise ValueError("decimal output must be finite")
    if value == ZERO:
        return "0"
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def public_value(value: Any) -> Any:
    """Convert model output to deterministic JSON-compatible scalar values."""
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, dict):
        return {str(key): public_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [public_value(item) for item in value]
    return value


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    def public_dict(self) -> dict[str, Any]:
        return public_value(self.model_dump(mode="python"))


class SandboxMandate(ClosedModel):
    """Unsigned P2-A boundary fixture; it is not authorization evidence."""

    mandate_id: str = Field(min_length=1, max_length=128)
    principal_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    asset: str = Field(min_length=1, max_length=64)
    side: Literal["BUY", "SELL"]
    maximum_quantity: Decimal
    price_floor: Decimal
    price_ceiling: Decimal
    valid_until: int = Field(ge=0, le=2**63 - 1)
    outside_market_price: Decimal

    @field_validator(
        "maximum_quantity", "price_floor", "price_ceiling",
        "outside_market_price", mode="before",
    )
    @classmethod
    def positive_decimals(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name, positive=True)

    @model_validator(mode="after")
    def price_range_is_ordered(self) -> "SandboxMandate":
        if self.price_floor > self.price_ceiling:
            raise ValueError("price_floor must not exceed price_ceiling")
        return self


class AgentProposal(ClosedModel):
    proposal_id: str = Field(min_length=1, max_length=128)
    round_id: str = Field(min_length=1, max_length=128)
    mandate_id: str = Field(min_length=1, max_length=128)
    principal_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    asset: str = Field(min_length=1, max_length=64)
    side: Literal["BUY", "SELL"]
    quantity: Decimal
    bid_or_ask_price: Decimal
    acceptable_partial_fill: bool
    reliability: Decimal
    reliability_fixture_version: str = Field(min_length=1, max_length=64)
    failure_cost_per_unit: Decimal
    proposal_commitment: str
    expires_at: int = Field(ge=0, le=2**63 - 1)

    @field_validator("quantity", "bid_or_ask_price", mode="before")
    @classmethod
    def positive_decimals(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name, positive=True)

    @field_validator("reliability", mode="before")
    @classmethod
    def reliability_decimal(cls, value: object) -> Decimal:
        return strict_decimal(value, field="reliability", maximum=ONE)

    @field_validator("failure_cost_per_unit", mode="before")
    @classmethod
    def failure_cost_decimal(cls, value: object) -> Decimal:
        return strict_decimal(value, field="failure_cost_per_unit")

    @field_validator("proposal_commitment")
    @classmethod
    def commitment_format(cls, value: str) -> str:
        if not _COMMITMENT.fullmatch(value):
            raise ValueError("proposal_commitment must be a lowercase 0x bytes32 value")
        return value


class MarketContext(ClosedModel):
    asset: str = Field(min_length=1, max_length=64)
    external_buy_price: Decimal
    external_sell_price: Decimal
    external_fee_per_unit: Decimal
    external_slippage_per_unit: Decimal
    as_of: int = Field(ge=0, le=2**63 - 1)

    @field_validator("external_buy_price", "external_sell_price", mode="before")
    @classmethod
    def positive_prices(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name, positive=True)

    @field_validator(
        "external_fee_per_unit", "external_slippage_per_unit", mode="before",
    )
    @classmethod
    def nonnegative_costs(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name)

    @model_validator(mode="after")
    def external_spread_is_valid(self) -> "MarketContext":
        if self.external_buy_price < self.external_sell_price:
            raise ValueError("external_buy_price must not be below external_sell_price")
        return self


class MechanismConfig(ClosedModel):
    mechanism_version: str = Field(min_length=1, max_length=64)
    price_tick: Decimal
    failure_penalty_weight: Decimal
    external_exposure_penalty_weight: Decimal
    tie_break_version: str = Field(min_length=1, max_length=64)
    maximum_selected_buyers: int = Field(default=1, ge=1, le=1024)
    maximum_selected_sellers: int = Field(default=1, ge=1, le=1024)

    @field_validator("price_tick", mode="before")
    @classmethod
    def positive_tick(cls, value: object) -> Decimal:
        return strict_decimal(value, field="price_tick", positive=True)

    @field_validator(
        "failure_penalty_weight", "external_exposure_penalty_weight",
        mode="before",
    )
    @classmethod
    def nonnegative_weights(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name)


class AllocationLine(ClosedModel):
    buyer_proposal_id: str
    seller_proposal_id: str
    quantity: Decimal
    internal_price: Decimal
    buyer_utility: Decimal
    seller_utility: Decimal
    gross_declared_surplus: Decimal
    pair_success_probability: Decimal
    expected_failure_cost: Decimal
    weighted_failure_penalty: Decimal
    external_exposure_penalty: Decimal
    risk_adjusted_surplus: Decimal

    @model_validator(mode="after")
    def accounting_is_consistent(self) -> "AllocationLine":
        if self.quantity <= ZERO or self.internal_price <= ZERO:
            raise ValueError("allocation quantity and price must be positive")
        if self.buyer_utility < ZERO or self.seller_utility < ZERO:
            raise ValueError("participant utility must not be negative")
        if not ZERO <= self.pair_success_probability <= ONE:
            raise ValueError("pair success probability must be within [0, 1]")
        if min(
            self.expected_failure_cost,
            self.weighted_failure_penalty,
            self.external_exposure_penalty,
        ) < ZERO:
            raise ValueError("risk penalties must not be negative")
        if self.gross_declared_surplus != self.buyer_utility + self.seller_utility:
            raise ValueError("gross surplus accounting mismatch")
        expected = (
            self.gross_declared_surplus
            - self.weighted_failure_penalty
            - self.external_exposure_penalty
        )
        if self.risk_adjusted_surplus != expected:
            raise ValueError("risk-adjusted surplus accounting mismatch")
        return self


class AllocationResult(ClosedModel):
    mechanism: Literal["price_only_baseline", "governed_strategic"]
    mechanism_version: str
    input_digest: str
    result_digest: str
    selected_proposals: tuple[str, ...]
    rejected_proposals: tuple[str, ...]
    rejection_reasons: dict[str, tuple[str, ...]]
    allocation_lines: tuple[AllocationLine, ...]
    gross_buy: Decimal
    gross_sell: Decimal
    internal_match: Decimal
    residual_buy: Decimal
    residual_sell: Decimal
    external_quantity_avoided: Decimal
    external_flow_reduction: Decimal
    participant_utilities: dict[str, Decimal]
    gross_declared_surplus: Decimal
    expected_failure_cost: Decimal
    weighted_failure_penalty: Decimal
    external_exposure_penalty: Decimal
    risk_adjusted_surplus: Decimal
    disclosure: tuple[str, ...]

    @model_validator(mode="after")
    def result_accounting_is_consistent(self) -> "AllocationResult":
        quantities = (
            self.gross_buy, self.gross_sell, self.internal_match,
            self.residual_buy, self.residual_sell,
            self.external_quantity_avoided,
        )
        if min(quantities, default=ZERO) < ZERO:
            raise ValueError("allocation quantities must not be negative")
        if self.gross_buy != self.internal_match + self.residual_buy:
            raise ValueError("gross buy accounting mismatch")
        if self.gross_sell != self.internal_match + self.residual_sell:
            raise ValueError("gross sell accounting mismatch")
        if self.external_quantity_avoided != self.internal_match * Decimal("2"):
            raise ValueError("external quantity avoided accounting mismatch")
        gross = self.gross_buy + self.gross_sell
        ratio = self.external_quantity_avoided / gross if gross else ZERO
        if self.external_flow_reduction != ratio:
            raise ValueError("external flow reduction accounting mismatch")
        if self.gross_declared_surplus != sum(
            (line.gross_declared_surplus for line in self.allocation_lines), ZERO
        ):
            raise ValueError("result gross surplus mismatch")
        if self.risk_adjusted_surplus != sum(
            (line.risk_adjusted_surplus for line in self.allocation_lines), ZERO
        ):
            raise ValueError("result risk-adjusted surplus mismatch")
        return self
