"""
Layer 1 — Perception & Decision Layer
AgentState: shared context passed between all LangGraph nodes.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, Optional
from typing_extensions import TypedDict


# ---------------------------------------------------------------------------
# Sub-structures (not graph state themselves, carried inside AgentState)
# ---------------------------------------------------------------------------

class OHLCV(TypedDict):
    timestamp: int          # Unix ms
    open: float
    high: float
    low: float
    close: float
    volume: float


class OrderBookLevel(TypedDict):
    price: float
    size: float


class MarketData(TypedDict):
    """Snapshot of a single symbol on a single exchange."""
    exchange: str
    symbol: str             # e.g. "BTC/USDT"
    timestamp: int          # Unix ms when fetched
    last_price: float
    bid: float
    ask: float
    volume_24h: float
    ohlcv: list[OHLCV]      # Recent candles (newest last)
    bids: list[OrderBookLevel]
    asks: list[OrderBookLevel]
    indicators: dict[str, Any]  # Computed by strategy nodes (RSI, MACD, BBands…)


class Position(TypedDict):
    symbol: str
    side: Literal["long", "short"]
    size: float
    entry_price: float
    unrealized_pnl: float
    leverage: float


class OpenOrder(TypedDict):
    order_id: str
    symbol: str
    side: Literal["buy", "sell"]
    order_type: Literal["limit", "market", "stop"]
    price: Optional[float]
    quantity: float
    filled: float
    status: str


class AccountState(TypedDict):
    """Snapshot of account balances and exposure."""
    exchange: str
    timestamp: int
    total_equity: float             # Total account value in quote currency
    available_balance: float        # Free margin / unreserved balance
    used_margin: float
    positions: list[Position]
    open_orders: list[OpenOrder]
    max_drawdown_pct: float         # Current drawdown from equity peak


class StrategySignal(TypedDict):
    """Raw signal output from a strategy calculation node."""
    strategy_name: str
    symbol: str
    direction: Literal["long", "short", "neutral"]
    strength: float             # 0.0–1.0
    reason: str                 # Human-readable rationale
    metadata: dict[str, Any]   # Strategy-specific extras (indicator values, etc.)


class TradeIntent(TypedDict):
    """
    A proposed trade action ready to be validated and routed to Layer 2.
    Produced by the decision node from one or more StrategySignals.
    """
    intent_id: str
    symbol: str
    exchange: str
    action: Literal["buy", "sell", "hold", "cancel"]
    order_type: Literal["limit", "market", "stop"]
    quantity: float
    price: Optional[float]      # None → market order
    stop_loss: Optional[float]
    take_profit: Optional[float]
    confidence: float           # 0.0–1.0, aggregated from signals
    strategy: str               # Originating strategy name
    signals: list[StrategySignal]
    metadata: dict[str, Any]


# ---------------------------------------------------------------------------
# AgentState — the single shared object flowing through the LangGraph
# ---------------------------------------------------------------------------

class AgentState(TypedDict):
    """
    Top-level state object threaded through every node of the Layer-1 graph.

    Reduction semantics:
      - list fields annotated with operator.add are *append-only* accumulators;
        each node emits only the new items it produced.
      - Scalar fields are replaced on each write.
    """

    # --- Perception ---
    # Each market-data fetch node appends its MarketData snapshots here.
    market_snapshots: Annotated[list[MarketData], operator.add]

    # --- Account context ---
    # Replaced wholesale by the account-fetch node each cycle.
    account: Optional[AccountState]

    # --- Strategy layer ---
    # Strategy nodes append their StrategySignal outputs.
    signals: Annotated[list[StrategySignal], operator.add]

    # --- Decision layer ---
    # Decision node appends validated TradeIntents.
    trade_intents: Annotated[list[TradeIntent], operator.add]

    # --- Control flow ---
    # Which symbols/exchanges to watch this cycle (set by the scheduler/config).
    watch_symbols: list[str]        # e.g. ["BTC/USDT", "ETH/USDT"]
    watch_exchanges: list[str]      # e.g. ["binance", "kraken"]

    # Cycle counter — incremented by the graph entrypoint each iteration.
    cycle: int

    # True when the decision node has produced at least one actionable intent.
    has_actionable_intent: bool

    # --- Error bus ---
    # Nodes append structured error strings; the supervisor node inspects these.
    errors: Annotated[list[str], operator.add]
