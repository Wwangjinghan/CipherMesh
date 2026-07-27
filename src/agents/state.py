"""
Shared state for the Bollinger-Band multi-agent pipeline.

DAG flow:
  Miner_Agent ──► Alpha_Agent ──► Risk_Agent ──► Orchestrator
"""

from __future__ import annotations

import operator
from typing import Annotated, Literal, Optional
from typing_extensions import TypedDict


class BollingerBands(TypedDict):
    upper: float
    middle: float       # SMA
    lower: float
    bandwidth: float    # (upper - lower) / middle  — volatility proxy


class RiskReport(TypedDict):
    approved: bool
    proposed_notional: float    # quantity × price
    max_allowed_notional: float # total_equity × risk_cap
    position_size: float        # approved quantity (may be clipped)
    stop_loss: float
    take_profit: float
    reason: str                 # human-readable verdict


class PipelineState(TypedDict):
    # ── Configuration (set at graph entry) ──────────────────────────────
    symbol: str                 # e.g. "BTC/USDT"
    exchange: str               # e.g. "binance"
    total_equity: float         # Portfolio value in USDT (for risk sizing)
    risk_cap: float             # Max fraction of equity per trade, e.g. 0.10
    bb_window: int              # Bollinger Band period, default 20
    bb_std: float               # Standard deviation multiplier, default 2.0

    # ── Miner_Agent output ───────────────────────────────────────────────
    prices: list[float]         # Historical close prices (newest last)
    current_price: float
    fetched_at: int             # Unix ms

    # ── Alpha_Agent output ───────────────────────────────────────────────
    bands: Optional[BollingerBands]
    signal: Literal["BUY", "SELL", "HOLD"]
    signal_reason: str          # e.g. "price 61500 < lower_band 62100"

    # ── Risk_Agent output ────────────────────────────────────────────────
    risk: Optional[RiskReport]

    # ── Orchestrator output ──────────────────────────────────────────────
    final_order: Optional[dict]  # Serialisable trade JSON or None
    witness: Optional[dict]      # ZK public inputs (see src/privacy/witness_generator.py)

    # ── Error bus (append-only across all nodes) ─────────────────────────
    errors: Annotated[list[str], operator.add]
