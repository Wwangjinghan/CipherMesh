"""
Unit tests for AgentState structure and reduction semantics.
Run with: pytest tests/layer1/test_state.py -v
"""

import pytest
from src.layer1_perception.state import (
    AgentState, MarketData, AccountState, TradeIntent, StrategySignal,
)


def _base_state() -> AgentState:
    return AgentState(
        market_snapshots=[],
        account=None,
        signals=[],
        trade_intents=[],
        watch_symbols=["BTC/USDT"],
        watch_exchanges=["binance"],
        cycle=0,
        has_actionable_intent=False,
        errors=[],
    )


def test_state_initialises():
    state = _base_state()
    assert state["cycle"] == 0
    assert state["market_snapshots"] == []
    assert state["has_actionable_intent"] is False


def test_list_fields_are_appendable():
    """operator.add reducer means node outputs accumulate rather than replace."""
    import operator
    existing_errors = ["old error"]
    new_errors = ["new error"]
    merged = operator.add(existing_errors, new_errors)
    assert merged == ["old error", "new error"]


def test_trade_intent_fields():
    intent = TradeIntent(
        intent_id="abc-123",
        symbol="BTC/USDT",
        exchange="binance",
        action="buy",
        order_type="limit",
        quantity=0.001,
        price=60000.0,
        stop_loss=58800.0,
        take_profit=62400.0,
        confidence=0.72,
        strategy="rsi_macd",
        signals=[],
        metadata={},
    )
    assert intent["action"] == "buy"
    assert intent["confidence"] == 0.72


def test_strategy_signal_directions():
    for direction in ("long", "short", "neutral"):
        sig = StrategySignal(
            strategy_name="test",
            symbol="ETH/USDT",
            direction=direction,
            strength=0.5,
            reason="test",
            metadata={},
        )
        assert sig["direction"] == direction
