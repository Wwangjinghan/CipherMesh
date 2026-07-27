"""
Node: make_decision
Aggregates StrategySignals into TradeIntents, applying basic position-size logic.
"""

import uuid
from typing import Optional
from ..state import AgentState, StrategySignal, TradeIntent


_CONFIDENCE_THRESHOLD = 0.55    # Minimum signal strength to generate an intent
_RISK_PCT = 0.01                 # Risk 1 % of equity per trade


def _size_from_equity(equity: float, price: float, risk_pct: float = _RISK_PCT) -> float:
    """Kelly-lite: allocate risk_pct of equity, divide by current price."""
    if price <= 0:
        return 0.0
    return round((equity * risk_pct) / price, 6)


def _signals_for_symbol(signals: list[StrategySignal], symbol: str) -> list[StrategySignal]:
    return [s for s in signals if s["symbol"] == symbol]


def _aggregate(signals: list[StrategySignal]) -> tuple[str, float]:
    """Majority vote + average strength across strategies."""
    if not signals:
        return "neutral", 0.0

    votes: dict[str, float] = {"long": 0.0, "short": 0.0, "neutral": 0.0}
    for sig in signals:
        votes[sig["direction"]] += sig["strength"]

    dominant = max(votes, key=lambda d: votes[d])
    total = sum(votes.values()) or 1.0
    confidence = votes[dominant] / total
    return dominant, round(confidence, 4)


def make_decision(state: AgentState) -> dict:
    intents: list[TradeIntent] = []
    errors: list[str] = []

    account = state.get("account")
    equity = account["total_equity"] if account else 1000.0   # Fallback for paper-trading
    signals = state.get("signals", [])
    snapshots = {s["symbol"]: s for s in state.get("market_snapshots", [])}

    processed_symbols: set[str] = set()
    for sig in signals:
        symbol = sig["symbol"]
        if symbol in processed_symbols:
            continue
        processed_symbols.add(symbol)

        symbol_signals = _signals_for_symbol(signals, symbol)
        direction, confidence = _aggregate(symbol_signals)

        if direction == "neutral" or confidence < _CONFIDENCE_THRESHOLD:
            continue

        snapshot = snapshots.get(symbol)
        if not snapshot:
            errors.append(f"decision:{symbol} — no market snapshot available")
            continue

        price: Optional[float] = snapshot["last_price"]
        action = "buy" if direction == "long" else "sell"
        quantity = _size_from_equity(equity, price)

        if quantity <= 0:
            errors.append(f"decision:{symbol} — computed quantity is zero")
            continue

        intents.append(TradeIntent(
            intent_id=str(uuid.uuid4()),
            symbol=symbol,
            exchange=snapshot["exchange"],
            action=action,
            order_type="limit",
            quantity=quantity,
            price=price,
            stop_loss=round(price * (0.98 if action == "buy" else 1.02), 8),
            take_profit=round(price * (1.04 if action == "buy" else 0.96), 8),
            confidence=confidence,
            strategy=symbol_signals[0]["strategy_name"],
            signals=symbol_signals,
            metadata={},
        ))

    return {
        "trade_intents": intents,
        "has_actionable_intent": len(intents) > 0,
        "errors": errors,
    }
