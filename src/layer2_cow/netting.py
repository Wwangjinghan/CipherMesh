"""Exact, backend-authoritative quantity accounting for coordinated batches."""

from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from pydantic import BaseModel, model_validator

from .models import Intent, OrderSide


ZERO = Decimal("0")


def canonical_decimal(value: Decimal) -> str:
    """Return a non-exponent decimal representation suitable for APIs/audit."""
    if value == ZERO:
        return "0"
    return format(value.normalize(), "f")


class ExactNettingSummary(BaseModel):
    gross_buy: Decimal
    gross_sell: Decimal
    internal_matched_quantity: Decimal
    residual_buy: Decimal
    residual_sell: Decimal
    net_exposure: Decimal
    external_execution_quantity: Decimal
    externally_avoided_quantity: Decimal
    netting_reduction_ratio: Decimal
    clearing_price: Decimal
    net_side: str | None
    matching_rule: str = "single-price maximum-volume call auction"

    @model_validator(mode="after")
    def validate_invariants(self) -> "ExactNettingSummary":
        quantities = (
            self.gross_buy, self.gross_sell,
            self.internal_matched_quantity, self.residual_buy,
            self.residual_sell, self.external_execution_quantity,
            self.externally_avoided_quantity,
        )
        if any(value < ZERO for value in quantities):
            raise ValueError("netting quantities cannot be negative")
        if self.gross_buy != self.internal_matched_quantity + self.residual_buy:
            raise ValueError("gross buy invariant failed")
        if self.gross_sell != self.internal_matched_quantity + self.residual_sell:
            raise ValueError("gross sell invariant failed")
        if self.net_exposure != self.gross_buy - self.gross_sell:
            raise ValueError("net exposure invariant failed")
        if self.external_execution_quantity != abs(self.net_exposure):
            raise ValueError("external execution invariant failed")
        if self.internal_matched_quantity > min(self.gross_buy, self.gross_sell):
            raise ValueError("internal match exceeds available volume")
        return self

    def api_dict(self) -> dict[str, str | None]:
        values = self.model_dump()
        return {
            key: canonical_decimal(value) if isinstance(value, Decimal) else value
            for key, value in values.items()
        }


def calculate_exact_netting(intents: Iterable[Intent]) -> ExactNettingSummary:
    """Apply the production matching rule using Decimal for all quantities/prices."""
    rows = list(intents)
    buys = [item for item in rows if item.side == OrderSide.BUY]
    sells = [item for item in rows if item.side == OrderSide.SELL]
    gross_buy = sum((Decimal(str(item.amount)) for item in buys), ZERO)
    gross_sell = sum((Decimal(str(item.amount)) for item in sells), ZERO)

    matched = ZERO
    clearing = ZERO
    if buys and sells:
        candidates = sorted({Decimal(str(item.limit_price)) for item in rows})
        curve: list[tuple[Decimal, Decimal]] = []
        for price in candidates:
            demand = sum(
                (Decimal(str(item.amount)) for item in buys
                 if Decimal(str(item.limit_price)) >= price),
                ZERO,
            )
            supply = sum(
                (Decimal(str(item.amount)) for item in sells
                 if Decimal(str(item.limit_price)) <= price),
                ZERO,
            )
            curve.append((price, min(demand, supply)))
        matched = max((volume for _, volume in curve), default=ZERO)
        if matched > ZERO:
            best_prices = [price for price, volume in curve if volume == matched]
            clearing = (min(best_prices) + max(best_prices)) / Decimal("2")

    residual_buy = gross_buy - matched
    residual_sell = gross_sell - matched
    net = gross_buy - gross_sell
    total_gross = gross_buy + gross_sell
    avoided = matched * Decimal("2")
    reduction = avoided / total_gross if total_gross else ZERO
    net_side = "BUY" if net > ZERO else "SELL" if net < ZERO else None
    return ExactNettingSummary(
        gross_buy=gross_buy,
        gross_sell=gross_sell,
        internal_matched_quantity=matched,
        residual_buy=residual_buy,
        residual_sell=residual_sell,
        net_exposure=net,
        external_execution_quantity=abs(net),
        externally_avoided_quantity=avoided,
        netting_reduction_ratio=reduction,
        clearing_price=clearing,
        net_side=net_side,
    )
