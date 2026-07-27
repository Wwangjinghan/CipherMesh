"""
Alpha_Agent  —  Bollinger Band mean-reversion strategy
───────────────────────────────────────────────────────
Rules
  BUY  : current_price < lower_band   (oversold, expect reversion upward)
  SELL : current_price > upper_band   (overbought, expect reversion downward)
  HOLD : price inside the bands

Bollinger Bands
  middle = SMA(window)
  upper  = middle + std_mult × σ(window)
  lower  = middle − std_mult × σ(window)
"""

from __future__ import annotations

import statistics
from typing import Literal

from .state import PipelineState, BollingerBands


# ── helpers ──────────────────────────────────────────────────────────────────

def _compute_bands(prices: list[float], window: int, std_mult: float) -> BollingerBands:
    if len(prices) < window:
        raise ValueError(f"need ≥{window} prices, got {len(prices)}")

    window_prices = prices[-window:]
    middle = statistics.mean(window_prices)
    sigma  = statistics.stdev(window_prices)        # sample std (n-1 denominator)

    upper = middle + std_mult * sigma
    lower = middle - std_mult * sigma
    bandwidth = (upper - lower) / middle if middle else 0.0

    return BollingerBands(
        upper=round(upper, 8),
        middle=round(middle, 8),
        lower=round(lower, 8),
        bandwidth=round(bandwidth, 6),
    )


def _generate_signal(
    price: float,
    bands: BollingerBands,
) -> tuple[Literal["BUY", "SELL", "HOLD"], str]:
    if price < bands["lower"]:
        pct = round((bands["lower"] - price) / bands["lower"] * 100, 3)
        return (
            "BUY",
            f"price {price} is {pct}% below lower_band {bands['lower']}"
            f" (middle={bands['middle']})",
        )
    if price > bands["upper"]:
        pct = round((price - bands["upper"]) / bands["upper"] * 100, 3)
        return (
            "SELL",
            f"price {price} is {pct}% above upper_band {bands['upper']}"
            f" (middle={bands['middle']})",
        )
    return (
        "HOLD",
        f"price {price} inside bands [{bands['lower']}, {bands['upper']}]",
    )


# ── node ─────────────────────────────────────────────────────────────────────

def alpha_agent(state: PipelineState) -> dict:
    prices        = state.get("prices", [])
    current_price = state.get("current_price", 0.0)
    window        = state.get("bb_window", 20)
    std_mult      = state.get("bb_std", 2.0)

    errors: list[str] = []

    try:
        bands  = _compute_bands(prices, window, std_mult)
        signal, reason = _generate_signal(current_price, bands)
    except ValueError as exc:
        errors.append(f"alpha: {exc}")
        return {
            "bands": None,
            "signal": "HOLD",
            "signal_reason": str(exc),
            "errors": errors,
        }

    return {
        "bands": bands,
        "signal": signal,
        "signal_reason": reason,
        "errors": errors,
    }
