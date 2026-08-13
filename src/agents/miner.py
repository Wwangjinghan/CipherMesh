"""
Miner_Agent
───────────
Fetches the last `bb_window + 20` 1-minute OHLCV candles from the configured
exchange via CCXT and populates `prices` + `current_price`.

In simulation mode (no API key), a synthetic random-walk series is generated
so the downstream agents can run without credentials.
"""

from __future__ import annotations

import os
import time
import random
import math
import ccxt

from .state import PipelineState


# ── helpers ──────────────────────────────────────────────────────────────────

def _simulated_prices(
    n: int,
    seed_price: float = 65_000.0,
    vol: float = 0.0015,
    seed: int = 42,
) -> list[float]:
    """Geometric random walk — realistic enough to stress-test BB logic."""
    generator = random.Random(seed)
    prices = [seed_price]
    for _ in range(n - 1):
        ret = generator.gauss(0, vol)
        prices.append(round(prices[-1] * math.exp(ret), 2))
    return prices


def _live_prices(exchange_id: str, symbol: str, limit: int) -> list[float]:
    client: ccxt.Exchange = getattr(ccxt, exchange_id)({"enableRateLimit": True})
    raw = client.fetch_ohlcv(symbol, timeframe="1m", limit=limit)
    return [float(c[4]) for c in raw]   # close prices


# ── node ─────────────────────────────────────────────────────────────────────

def miner_agent(state: PipelineState) -> dict:
    """
    LangGraph node.  Returns only the keys it owns so other fields are untouched.
    """
    symbol      = state["symbol"]
    exchange_id = state["exchange"]
    needed      = state.get("bb_window", 20) + 20   # extra buffer for rolling std

    errors: list[str] = []
    prices: list[float] = []

    # Prefer live data; fall back to simulation when no creds are present
    api_key = os.getenv(f"{exchange_id.upper()}_API_KEY", "")
    use_live = bool(api_key)

    try:
        if use_live:
            prices = _live_prices(exchange_id, symbol, needed)
        else:
            prices = _simulated_prices(needed)
            errors.append(
                f"miner: no API key for {exchange_id} — using simulated prices"
            )
    except Exception as exc:
        errors.append(f"miner: fetch failed ({exc}) — falling back to simulation")
        prices = _simulated_prices(needed)

    current_price = prices[-1] if prices else 0.0

    return {
        "prices": prices,
        "current_price": current_price,
        "fetched_at": int(time.time() * 1000),
        "errors": errors,
    }
