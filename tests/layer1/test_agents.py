"""
Unit tests for the multi-agent BB pipeline.
Run with: pytest tests/layer1/test_agents.py -v
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from src.agents.state import PipelineState, BollingerBands
from src.agents.alpha import _compute_bands, _generate_signal
from src.agents.risk import risk_agent
from src.agents.orchestrator import orchestrator


@pytest.fixture(autouse=True)
def _isolate_unit_tests_from_ezkl(monkeypatch):
    """Agent unit tests do not execute the EZKL prover."""
    manager = MagicMock()
    manager.gen_zk_proof.return_value = Path(__file__)
    monkeypatch.setattr(
        "src.agents.orchestrator._get_ezkl_manager",
        lambda *_args, **_kwargs: manager,
    )


# ── helpers ───────────────────────────────────────────────────────────────────

def _base_state(**overrides) -> PipelineState:
    base: PipelineState = {
        "symbol": "BTC/USDT",
        "exchange": "binance",
        "total_equity": 10_000.0,
        "risk_cap": 0.10,
        "bb_window": 20,
        "bb_std": 2.0,
        "prices": [65_000.0] * 40,
        "current_price": 65_000.0,
        "fetched_at": 0,
        "bands": None,
        "signal": "HOLD",
        "signal_reason": "",
        "risk": None,
        "final_order": None,
        "errors": [],
    }
    base.update(overrides)
    return base


# ── Alpha_Agent ───────────────────────────────────────────────────────────────

class TestAlphaAgent:
    def test_buy_signal_below_lower_band(self):
        # Make most prices high so the current low price is below lower band
        prices = [65_000.0] * 19 + [59_000.0]   # sharp drop at end
        bands = _compute_bands(prices, window=20, std_mult=2.0)
        signal, reason = _generate_signal(59_000.0, bands)
        assert signal == "BUY"
        assert "below lower_band" in reason

    def test_sell_signal_above_upper_band(self):
        prices = [65_000.0] * 19 + [72_000.0]
        bands = _compute_bands(prices, window=20, std_mult=2.0)
        signal, reason = _generate_signal(72_000.0, bands)
        assert signal == "SELL"
        assert "above upper_band" in reason

    def test_hold_signal_inside_bands(self):
        prices = [65_000.0] * 20
        bands = _compute_bands(prices, window=20, std_mult=2.0)
        # All prices identical → std=0 → upper=lower=middle; any price equals middle
        # Use a price series with real variance
        import random
        random.seed(0)
        prices2 = [65_000 + random.gauss(0, 100) for _ in range(20)]
        bands2 = _compute_bands(prices2, window=20, std_mult=2.0)
        # Mid-band price should be HOLD
        mid_price = bands2["middle"]
        signal, _ = _generate_signal(mid_price, bands2)
        assert signal == "HOLD"

    def test_insufficient_data_raises(self):
        with pytest.raises(ValueError, match="need"):
            _compute_bands([65_000.0] * 10, window=20, std_mult=2.0)


# ── Risk_Agent ────────────────────────────────────────────────────────────────

class TestRiskAgent:
    def test_hold_signal_always_rejected(self):
        state = _base_state(signal="HOLD")
        result = risk_agent(state)
        assert result["risk"]["approved"] is False

    def test_buy_approved_within_cap(self):
        state = _base_state(signal="BUY", current_price=65_000.0, total_equity=10_000.0, risk_cap=0.10)
        result = risk_agent(state)
        r = result["risk"]
        assert r["approved"] is True
        assert r["proposed_notional"] <= 10_000.0 * 0.10 + 0.05   # rounding tolerance (qty rounded to 6dp)
        assert r["stop_loss"] < 65_000.0      # SL below entry for BUY
        assert r["take_profit"] > 65_000.0    # TP above entry for BUY

    def test_sell_stop_above_entry(self):
        state = _base_state(signal="SELL", current_price=65_000.0)
        result = risk_agent(state)
        r = result["risk"]
        assert r["stop_loss"] > 65_000.0      # SL above entry for SELL
        assert r["take_profit"] < 65_000.0    # TP below entry for SELL

    def test_zero_price_rejected(self):
        state = _base_state(signal="BUY", current_price=0.0)
        result = risk_agent(state)
        assert result["risk"]["approved"] is False
        assert result["errors"]


# ── Orchestrator ──────────────────────────────────────────────────────────────

class TestOrchestrator:
    def _approved_risk(self, price: float = 65_000.0):
        from src.agents.state import RiskReport
        return RiskReport(
            approved=True,
            proposed_notional=price * 0.001,
            max_allowed_notional=1_000.0,
            position_size=0.001,
            stop_loss=price * 0.98,
            take_profit=price * 1.04,
            reason="ok",
        )

    def test_order_generated_on_buy(self):
        bands = BollingerBands(upper=67_000.0, middle=65_000.0, lower=63_000.0, bandwidth=0.06)
        state = _base_state(
            signal="BUY",
            current_price=62_000.0,
            bands=bands,
            risk=self._approved_risk(62_000.0),
        )
        result = orchestrator(state)
        order = result["final_order"]
        assert order is not None
        assert order["action"] == "BUY"
        assert order["order_type"] == "LIMIT"
        assert "order_id" in order

    def test_no_order_on_hold(self):
        state = _base_state(signal="HOLD")
        result = orchestrator(state)
        assert result["final_order"] is None

    def test_no_order_when_risk_rejected(self):
        from src.agents.state import RiskReport
        bad_risk = RiskReport(
            approved=False, proposed_notional=0.0, max_allowed_notional=0.0,
            position_size=0.0, stop_loss=0.0, take_profit=0.0, reason="rejected",
        )
        state = _base_state(signal="BUY", risk=bad_risk)
        result = orchestrator(state)
        assert result["final_order"] is None
        assert result["errors"]
