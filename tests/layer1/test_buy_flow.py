"""
tests/layer1/test_buy_flow.py
──────────────────────────────
Complete BUY-decision flow test using deterministic mock data.
No network calls, no randomness — every expected value is derived
from the same helper functions used by the production nodes, so
this file validates DAG wiring and data-flow contracts, not just
the arithmetic.

Mock scenario
─────────────
  Symbol        : BTC/USDT   Exchange : binance (CCXT never called)
  Price series  : 40 candles
                   · first 20 → buffer (ignored by BB window)
                   · last 20  → sinusoidal ±200 cluster around 65 000
  Current price : 63 000  →  below lower_band  →  BUY
  Portfolio     : 10 000 USDT,  risk_cap = 10 %

Expected pipeline state after a successful BUY run
───────────────────────────────────────────────────
  signal         = "BUY"
  risk.approved  = True
  quantity       = round(1 000 / 63 000, 6)  = 0.015873 BTC
  notional       ≈ 1 000 USDT
  stop_loss      = round(63 000 × 0.98, 8)   = 61 740.0
  take_profit    = round(63 000 × 1.04, 8)   = 65 520.0
  final_order    ≠ None
  witness        ≠ None  (decision_hash + witness_hash chain intact)
"""

from __future__ import annotations

import math
import os
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# ── production helpers used to derive expected values ─────────────────────────
from src.agents.alpha import _compute_bands
from src.agents.miner import _simulated_prices
from src.agents.risk import _STOP_PCT, _TARGET_PCT
from src.agents.state import BollingerBands, PipelineState, RiskReport
from src.privacy.witness_generator import (
    _commit_decision,
    _commit_prices,
    _commit_witness,
)


@pytest.fixture(autouse=True)
def _isolate_unit_tests_from_ezkl(monkeypatch):
    """This suite tests the agent DAG; EZKL is covered by integration tests."""
    manager = MagicMock()
    manager.gen_zk_proof.return_value = Path(__file__)
    monkeypatch.setattr(
        "src.agents.orchestrator._get_ezkl_manager",
        lambda *_args, **_kwargs: manager,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Mock data  (module-level constants — computed once, reused across all tests)
# ══════════════════════════════════════════════════════════════════════════════

# 40 candles: first 20 are a flat 65 000 buffer (outside the BB window),
# last 20 oscillate sinusoidally so the band has a real, non-zero width.
_BUFFER = [65_000.0] * 20
_WINDOW = [round(65_000.0 + math.sin(i * 0.314) * 200.0, 2) for i in range(20)]
MOCK_PRICES: list[float] = _BUFFER + _WINDOW

MOCK_CURRENT_PRICE  = 63_000.0      # target: below lower_band → BUY
MOCK_FETCHED_AT     = 1_700_000_000_000  # fixed Unix ms timestamp
MOCK_SYMBOL         = "BTC/USDT"
MOCK_EXCHANGE       = "binance"
MOCK_EQUITY         = 10_000.0
MOCK_RISK_CAP       = 0.10
MOCK_BB_WINDOW      = 20
MOCK_BB_STD         = 2.0

# ── pre-computed expected values (derived, not hard-coded) ────────────────────
_EXPECTED_BANDS: BollingerBands = _compute_bands(MOCK_PRICES, MOCK_BB_WINDOW, MOCK_BB_STD)

_EXPECTED_QTY      = round((MOCK_EQUITY * MOCK_RISK_CAP) / MOCK_CURRENT_PRICE, 6)
_EXPECTED_NOTIONAL = round(_EXPECTED_QTY * MOCK_CURRENT_PRICE, 2)
_EXPECTED_SL       = round(MOCK_CURRENT_PRICE * (1 - _STOP_PCT),   8)
_EXPECTED_TP       = round(MOCK_CURRENT_PRICE * (1 + _TARGET_PCT),  8)


# ══════════════════════════════════════════════════════════════════════════════
# Shared state factory
# ══════════════════════════════════════════════════════════════════════════════

def _make_state(**overrides) -> PipelineState:
    """Return a fully-populated PipelineState primed for a BUY scenario."""
    base: PipelineState = {
        "symbol":        MOCK_SYMBOL,
        "exchange":      MOCK_EXCHANGE,
        "total_equity":  MOCK_EQUITY,
        "risk_cap":      MOCK_RISK_CAP,
        "bb_window":     MOCK_BB_WINDOW,
        "bb_std":        MOCK_BB_STD,
        "prices":        MOCK_PRICES,
        "current_price": MOCK_CURRENT_PRICE,
        "fetched_at":    MOCK_FETCHED_AT,
        "bands":         None,
        "signal":        "HOLD",
        "signal_reason": "",
        "risk":          None,
        "final_order":   None,
        "witness":       None,
        "errors":        [],
    }
    base.update(overrides)
    return base


def _approved_risk() -> RiskReport:
    """RiskReport matching the BUY scenario's expected values."""
    return RiskReport(
        approved=True,
        proposed_notional=_EXPECTED_NOTIONAL,
        max_allowed_notional=round(MOCK_EQUITY * MOCK_RISK_CAP, 2),
        position_size=_EXPECTED_QTY,
        stop_loss=_EXPECTED_SL,
        take_profit=_EXPECTED_TP,
        reason="ok",
    )


# ══════════════════════════════════════════════════════════════════════════════
# 0.  Fixture self-validation
#     Verifies the mock data actually triggers a BUY before any other test runs.
# ══════════════════════════════════════════════════════════════════════════════

class TestMockScenario:
    """Guard: if these fail the mock data is broken, not the production code."""

    def test_price_series_has_correct_length(self):
        assert len(MOCK_PRICES) == 40

    def test_window_slice_has_nonzero_variance(self):
        window = MOCK_PRICES[-MOCK_BB_WINDOW:]
        import statistics
        assert statistics.stdev(window) > 0, "BB std must be > 0 or band collapses"

    def test_current_price_is_below_lower_band(self):
        assert MOCK_CURRENT_PRICE < _EXPECTED_BANDS["lower"], (
            f"Mock scenario broken: current_price {MOCK_CURRENT_PRICE} must be "
            f"< lower_band {_EXPECTED_BANDS['lower']} to trigger BUY"
        )

    def test_expected_qty_is_positive(self):
        assert _EXPECTED_QTY > 0

    def test_expected_sl_below_entry(self):
        assert _EXPECTED_SL < MOCK_CURRENT_PRICE

    def test_expected_tp_above_entry(self):
        assert _EXPECTED_TP > MOCK_CURRENT_PRICE


# ══════════════════════════════════════════════════════════════════════════════
# 1.  Miner_Agent
# ══════════════════════════════════════════════════════════════════════════════

class TestMinerNode:
    """
    Miner is patched at two levels:
      • os.environ  →  no API key  →  simulation branch taken
      • _simulated_prices  →  returns MOCK_PRICES (deterministic)
    CCXT is never imported in the hot path.
    """

    def _run(self) -> dict:
        from src.agents.miner import miner_agent
        state = _make_state()
        with patch.dict(os.environ, {}, clear=False), \
             patch("src.agents.miner._simulated_prices", return_value=MOCK_PRICES) as mock_sim:
            result = miner_agent(state)
            # verify the simulation path was taken (not live)
            mock_sim.assert_called_once()
        return result

    def test_returns_mock_prices(self):
        result = self._run()
        assert result["prices"] == MOCK_PRICES

    def test_current_price_is_last_element(self):
        result = self._run()
        assert result["current_price"] == MOCK_PRICES[-1]

    def test_fetched_at_is_recent_unix_ms(self):
        import time
        result = self._run()
        # Must be within 5 seconds of now
        assert abs(result["fetched_at"] - int(time.time() * 1000)) < 5_000

    def test_emits_simulation_warning(self):
        result = self._run()
        assert any("simulated" in e for e in result["errors"])

    def test_live_path_called_when_api_key_set(self):
        from src.agents.miner import miner_agent
        state = _make_state()
        with patch.dict(os.environ, {"BINANCE_API_KEY": "test-key"}), \
             patch("src.agents.miner._live_prices", return_value=MOCK_PRICES) as mock_live:
            miner_agent(state)
            mock_live.assert_called_once_with("binance", MOCK_SYMBOL, MOCK_BB_WINDOW + 20)

    def test_fallback_to_simulation_on_ccxt_error(self):
        from src.agents.miner import miner_agent
        state = _make_state()
        with patch.dict(os.environ, {"BINANCE_API_KEY": "bad-key"}), \
             patch("src.agents.miner._live_prices", side_effect=Exception("timeout")), \
             patch("src.agents.miner._simulated_prices", return_value=MOCK_PRICES):
            result = miner_agent(state)
        assert result["prices"] == MOCK_PRICES
        assert any("fetch failed" in e for e in result["errors"])


# ══════════════════════════════════════════════════════════════════════════════
# 2.  Alpha_Agent
# ══════════════════════════════════════════════════════════════════════════════

class TestAlphaNode:
    def _run(self, **overrides) -> dict:
        from src.agents.alpha import alpha_agent
        return alpha_agent(_make_state(**overrides))

    def test_signal_is_buy(self):
        result = self._run()
        assert result["signal"] == "BUY"

    def test_signal_reason_mentions_lower_band(self):
        result = self._run()
        assert "lower_band" in result["signal_reason"]

    def test_bands_match_precomputed_values(self):
        result = self._run()
        b = result["bands"]
        assert b is not None
        assert b["upper"]  == pytest.approx(_EXPECTED_BANDS["upper"],  rel=1e-6)
        assert b["middle"] == pytest.approx(_EXPECTED_BANDS["middle"], rel=1e-6)
        assert b["lower"]  == pytest.approx(_EXPECTED_BANDS["lower"],  rel=1e-6)

    def test_bandwidth_is_positive(self):
        result = self._run()
        assert result["bands"]["bandwidth"] > 0

    def test_no_errors_on_valid_input(self):
        result = self._run()
        assert result["errors"] == []

    def test_hold_when_price_inside_bands(self):
        mid = _EXPECTED_BANDS["middle"]
        result = self._run(current_price=mid)
        assert result["signal"] == "HOLD"

    def test_sell_when_price_above_upper_band(self):
        above = _EXPECTED_BANDS["upper"] + 500.0
        result = self._run(current_price=above)
        assert result["signal"] == "SELL"

    def test_error_and_hold_when_too_few_prices(self):
        result = self._run(prices=[65_000.0] * 5)
        assert result["signal"] == "HOLD"
        assert result["errors"]


# ══════════════════════════════════════════════════════════════════════════════
# 3.  Risk_Agent
# ══════════════════════════════════════════════════════════════════════════════

class TestRiskNode:
    def _run(self, **overrides) -> dict:
        from src.agents.risk import risk_agent
        return risk_agent(_make_state(signal="BUY", **overrides))

    def test_approved_for_valid_buy(self):
        result = self._run()
        assert result["risk"]["approved"] is True

    def test_position_size_respects_cap(self):
        r = self._run()["risk"]
        assert r["proposed_notional"] <= MOCK_EQUITY * MOCK_RISK_CAP + 0.01

    def test_position_size_exact_value(self):
        r = self._run()["risk"]
        assert r["position_size"] == pytest.approx(_EXPECTED_QTY, rel=1e-5)

    def test_notional_exact_value(self):
        r = self._run()["risk"]
        assert r["proposed_notional"] == pytest.approx(_EXPECTED_NOTIONAL, rel=1e-4)

    def test_stop_loss_is_two_pct_below_entry(self):
        r = self._run()["risk"]
        assert r["stop_loss"] == pytest.approx(_EXPECTED_SL, rel=1e-7)

    def test_take_profit_is_four_pct_above_entry(self):
        r = self._run()["risk"]
        assert r["take_profit"] == pytest.approx(_EXPECTED_TP, rel=1e-7)

    def test_rr_ratio_is_two_to_one(self):
        r = self._run()["risk"]
        reward = r["take_profit"] - MOCK_CURRENT_PRICE
        risk   = MOCK_CURRENT_PRICE - r["stop_loss"]
        assert reward / risk == pytest.approx(2.0, rel=1e-5)

    def test_no_errors_on_valid_input(self):
        result = self._run()
        assert result["errors"] == []

    def test_rejected_when_price_is_zero(self):
        result = self._run(current_price=0.0)
        assert result["risk"]["approved"] is False
        assert result["errors"]

    def test_hold_signal_produces_unapproved_report(self):
        from src.agents.risk import risk_agent
        result = risk_agent(_make_state(signal="HOLD"))
        assert result["risk"]["approved"] is False
        assert result["errors"] == []

    def test_max_allowed_notional_stored_correctly(self):
        r = self._run()["risk"]
        expected_max = round(MOCK_EQUITY * MOCK_RISK_CAP, 2)
        assert r["max_allowed_notional"] == pytest.approx(expected_max, rel=1e-6)


# ══════════════════════════════════════════════════════════════════════════════
# 4.  Orchestrator
# ══════════════════════════════════════════════════════════════════════════════

class TestOrchestratorNode:
    def _buy_state(self) -> PipelineState:
        return _make_state(
            signal="BUY",
            signal_reason="price 63000 below lower_band",
            current_price=MOCK_CURRENT_PRICE,
            bands=_EXPECTED_BANDS,
            risk=_approved_risk(),
        )

    def test_final_order_is_not_none(self):
        from src.agents.orchestrator import orchestrator
        result = orchestrator(self._buy_state())
        assert result["final_order"] is not None

    def test_order_action_is_buy(self):
        from src.agents.orchestrator import orchestrator
        order = orchestrator(self._buy_state())["final_order"]
        assert order["action"] == "BUY"

    def test_order_type_is_limit(self):
        from src.agents.orchestrator import orchestrator
        order = orchestrator(self._buy_state())["final_order"]
        assert order["order_type"] == "LIMIT"

    def test_order_contains_all_required_fields(self):
        from src.agents.orchestrator import orchestrator
        order = orchestrator(self._buy_state())["final_order"]
        required = {
            "order_id", "timestamp", "exchange", "symbol", "action",
            "order_type", "quantity", "entry_price", "stop_loss",
            "take_profit", "notional", "confidence", "witness_hash", "meta",
        }
        assert required <= set(order.keys()), (
            f"Missing fields: {required - set(order.keys())}"
        )

    def test_order_id_is_valid_uuid(self):
        from src.agents.orchestrator import orchestrator
        order = orchestrator(self._buy_state())["final_order"]
        uuid.UUID(order["order_id"])  # raises ValueError on invalid UUID

    def test_order_prices_match_expected(self):
        from src.agents.orchestrator import orchestrator
        order = orchestrator(self._buy_state())["final_order"]
        assert order["entry_price"] == pytest.approx(MOCK_CURRENT_PRICE)
        assert order["stop_loss"]   == pytest.approx(_EXPECTED_SL,       rel=1e-7)
        assert order["take_profit"] == pytest.approx(_EXPECTED_TP,       rel=1e-7)
        assert order["quantity"]    == pytest.approx(_EXPECTED_QTY,      rel=1e-5)
        assert order["notional"]    == pytest.approx(_EXPECTED_NOTIONAL, rel=1e-4)

    def test_meta_contains_band_values(self):
        from src.agents.orchestrator import orchestrator
        meta = orchestrator(self._buy_state())["final_order"]["meta"]
        assert meta["bb_upper"]  == pytest.approx(_EXPECTED_BANDS["upper"],  rel=1e-6)
        assert meta["bb_middle"] == pytest.approx(_EXPECTED_BANDS["middle"], rel=1e-6)
        assert meta["bb_lower"]  == pytest.approx(_EXPECTED_BANDS["lower"],  rel=1e-6)

    def test_witness_is_attached(self):
        from src.agents.orchestrator import orchestrator
        result = orchestrator(self._buy_state())
        assert result["witness"] is not None

    def test_witness_hash_embedded_in_order(self):
        from src.agents.orchestrator import orchestrator
        result = orchestrator(self._buy_state())
        assert result["final_order"]["witness_hash"] == result["witness"]["witness_hash"]

    def test_no_order_and_no_witness_on_hold(self):
        from src.agents.orchestrator import orchestrator
        result = orchestrator(_make_state(signal="HOLD"))
        assert result["final_order"] is None
        assert result["witness"] is None

    def test_no_order_when_risk_rejected(self):
        from src.agents.orchestrator import orchestrator
        bad_risk = RiskReport(
            approved=False, proposed_notional=0.0, max_allowed_notional=0.0,
            position_size=0.0, stop_loss=0.0, take_profit=0.0, reason="rejected",
        )
        result = orchestrator(_make_state(signal="BUY", bands=_EXPECTED_BANDS, risk=bad_risk))
        assert result["final_order"] is None
        assert any("risk rejected" in e for e in result["errors"])

    def test_no_errors_on_clean_buy(self):
        from src.agents.orchestrator import orchestrator
        result = orchestrator(self._buy_state())
        assert result["errors"] == []


# ══════════════════════════════════════════════════════════════════════════════
# 5.  Witness integrity (deep verification)
# ══════════════════════════════════════════════════════════════════════════════

class TestWitnessIntegrity:
    def _witness(self) -> dict:
        from src.agents.orchestrator import orchestrator
        return orchestrator(
            _make_state(
                signal="BUY",
                signal_reason="price 63000 below lower_band",
                current_price=MOCK_CURRENT_PRICE,
                bands=_EXPECTED_BANDS,
                risk=_approved_risk(),
            )
        )["witness"]

    def test_decision_hash_matches_decision_summary(self):
        w = self._witness()
        expected = _commit_decision(w["decision_summary"])
        assert w["decision_hash"] == expected

    def test_witness_hash_seals_entire_object(self):
        w = self._witness()
        expected = _commit_witness(
            w["witness_version"],
            w["created_at"],
            w["market_snapshot"],
            w["risk_params"],
            w["decision_summary"],
            w["decision_hash"],
        )
        assert w["witness_hash"] == expected

    def test_prices_commitment_matches_mock_prices(self):
        w = self._witness()
        expected = _commit_prices(MOCK_PRICES)
        assert w["market_snapshot"]["prices_commitment"] == expected

    def test_prices_count_matches_mock_prices_length(self):
        w = self._witness()
        assert w["market_snapshot"]["prices_count"] == len(MOCK_PRICES)

    def test_market_snapshot_signal_is_buy(self):
        w = self._witness()
        assert w["market_snapshot"]["signal"] == "BUY"

    def test_risk_params_match_config(self):
        w = self._witness()
        rp = w["risk_params"]
        assert rp["total_equity"] == MOCK_EQUITY
        assert rp["risk_cap"]     == MOCK_RISK_CAP
        assert rp["stop_loss_pct"]    == pytest.approx(0.02)
        assert rp["take_profit_pct"]  == pytest.approx(0.04)

    def test_decision_summary_matches_order(self):
        from src.agents.orchestrator import orchestrator
        result = orchestrator(
            _make_state(
                signal="BUY",
                signal_reason="price 63000 below lower_band",
                current_price=MOCK_CURRENT_PRICE,
                bands=_EXPECTED_BANDS,
                risk=_approved_risk(),
            )
        )
        ds = result["witness"]["decision_summary"]
        order = result["final_order"]
        assert ds["action"]      == order["action"]
        assert ds["entry_price"] == pytest.approx(order["entry_price"])
        assert ds["stop_loss"]   == pytest.approx(order["stop_loss"])
        assert ds["take_profit"] == pytest.approx(order["take_profit"])
        assert ds["quantity"]    == pytest.approx(order["quantity"])

    def test_tampering_decision_breaks_witness_hash(self):
        w = dict(self._witness())
        w["decision_summary"] = dict(w["decision_summary"])
        w["decision_summary"]["quantity"] = 9_999_999.0
        w["decision_hash"] = _commit_decision(w["decision_summary"])
        recomputed = _commit_witness(
            w["witness_version"],
            w["created_at"],
            w["market_snapshot"],
            w["risk_params"],
            w["decision_summary"],
            w["decision_hash"],
        )
        assert recomputed != w["witness_hash"], (
            "Witness hash must change when decision_summary is tampered"
        )

    def test_field_elements_are_non_negative_ints(self):
        from src.privacy.witness_generator import witness_to_field_elements
        w = self._witness()
        fe = witness_to_field_elements(w)
        assert all(isinstance(v, int) and v >= 0 for v in fe)

    def test_field_elements_length_is_fixed(self):
        from src.privacy.witness_generator import witness_to_field_elements
        w = self._witness()
        fe = witness_to_field_elements(w)
        # 8 market + 5 risk + 6 decision + 2 Poseidon commitments = 21
        assert len(fe) == 21, f"Circuit public-input count changed: got {len(fe)}"


# ══════════════════════════════════════════════════════════════════════════════
# 6.  Full pipeline  (end-to-end DAG run, Miner_Agent mocked)
# ══════════════════════════════════════════════════════════════════════════════

def _mock_miner(state: PipelineState) -> dict:
    """
    Drop-in replacement for miner_agent that returns MOCK_PRICES
    without touching CCXT or the filesystem.
    """
    return {
        "prices":        MOCK_PRICES,
        "current_price": MOCK_CURRENT_PRICE,
        "fetched_at":    MOCK_FETCHED_AT,
        "errors":        ["miner: mock data injected by test suite"],
    }


@pytest.fixture(scope="class")
def buy_pipeline_result():
    """
    Run the full LangGraph DAG once per class, with Miner_Agent patched.
    All tests in TestFullBuyPipeline share this single invocation.
    """
    from src.agents.graph import build_graph

    initial = _make_state()
    manager = MagicMock()
    manager.gen_zk_proof.return_value = Path(__file__)
    with patch("src.agents.graph.miner_agent", side_effect=_mock_miner), \
         patch("src.agents.orchestrator._get_ezkl_manager", return_value=manager):
        graph = build_graph()
        return graph.invoke(initial)


@pytest.mark.usefixtures("buy_pipeline_result")
class TestFullBuyPipeline:
    """
    End-to-end assertions on the terminal PipelineState after a full DAG run.
    Miner_Agent is mocked; Alpha, Risk, Orchestrator run their real production code.
    """

    # ── Miner outputs ──────────────────────────────────────────────────────

    def test_prices_propagated_from_miner(self, buy_pipeline_result):
        assert buy_pipeline_result["prices"] == MOCK_PRICES

    def test_current_price_propagated_from_miner(self, buy_pipeline_result):
        assert buy_pipeline_result["current_price"] == MOCK_CURRENT_PRICE

    # ── Alpha outputs ──────────────────────────────────────────────────────

    def test_signal_is_buy(self, buy_pipeline_result):
        assert buy_pipeline_result["signal"] == "BUY"

    def test_bands_populated(self, buy_pipeline_result):
        b = buy_pipeline_result["bands"]
        assert b is not None
        assert b["upper"]  > b["middle"] > b["lower"]

    def test_current_price_below_lower_band(self, buy_pipeline_result):
        lower = buy_pipeline_result["bands"]["lower"]
        assert MOCK_CURRENT_PRICE < lower

    # ── Risk outputs ───────────────────────────────────────────────────────

    def test_risk_approved(self, buy_pipeline_result):
        assert buy_pipeline_result["risk"]["approved"] is True

    def test_position_size_within_cap(self, buy_pipeline_result):
        r = buy_pipeline_result["risk"]
        assert r["proposed_notional"] <= MOCK_EQUITY * MOCK_RISK_CAP + 0.01

    def test_stop_loss_below_entry(self, buy_pipeline_result):
        r = buy_pipeline_result["risk"]
        assert r["stop_loss"] < MOCK_CURRENT_PRICE

    def test_take_profit_above_entry(self, buy_pipeline_result):
        r = buy_pipeline_result["risk"]
        assert r["take_profit"] > MOCK_CURRENT_PRICE

    # ── Order output ───────────────────────────────────────────────────────

    def test_final_order_is_produced(self, buy_pipeline_result):
        assert buy_pipeline_result["final_order"] is not None

    def test_order_action_is_buy(self, buy_pipeline_result):
        assert buy_pipeline_result["final_order"]["action"] == "BUY"

    def test_order_id_is_valid_uuid(self, buy_pipeline_result):
        uuid.UUID(buy_pipeline_result["final_order"]["order_id"])

    def test_order_entry_price_matches_current_price(self, buy_pipeline_result):
        order = buy_pipeline_result["final_order"]
        assert order["entry_price"] == pytest.approx(MOCK_CURRENT_PRICE)

    def test_order_stop_loss_exact(self, buy_pipeline_result):
        order = buy_pipeline_result["final_order"]
        assert order["stop_loss"] == pytest.approx(_EXPECTED_SL, rel=1e-7)

    def test_order_take_profit_exact(self, buy_pipeline_result):
        order = buy_pipeline_result["final_order"]
        assert order["take_profit"] == pytest.approx(_EXPECTED_TP, rel=1e-7)

    def test_order_quantity_exact(self, buy_pipeline_result):
        order = buy_pipeline_result["final_order"]
        assert order["quantity"] == pytest.approx(_EXPECTED_QTY, rel=1e-5)

    def test_order_notional_within_risk_cap(self, buy_pipeline_result):
        order = buy_pipeline_result["final_order"]
        assert order["notional"] == pytest.approx(_EXPECTED_NOTIONAL, rel=1e-4)

    # ── Witness output ─────────────────────────────────────────────────────

    def test_witness_attached(self, buy_pipeline_result):
        assert buy_pipeline_result["witness"] is not None

    def test_witness_hash_ties_order_to_witness(self, buy_pipeline_result):
        order   = buy_pipeline_result["final_order"]
        witness = buy_pipeline_result["witness"]
        assert order["witness_hash"] == witness["witness_hash"]

    def test_witness_decision_hash_is_valid_poseidon(self, buy_pipeline_result):
        h = buy_pipeline_result["witness"]["decision_hash"]
        assert len(h) == 64 and all(c in "0123456789abcdef" for c in h)

    def test_witness_integrity_seal_valid(self, buy_pipeline_result):
        w = buy_pipeline_result["witness"]
        assert w["witness_hash"] == _commit_witness(
            w["witness_version"],
            w["created_at"],
            w["market_snapshot"],
            w["risk_params"],
            w["decision_summary"],
            w["decision_hash"],
        )

    # ── Error bus ──────────────────────────────────────────────────────────

    def test_only_non_fatal_errors(self, buy_pipeline_result):
        """
        The only allowed error is the miner's "mock data injected" warning.
        Any error from Alpha, Risk, or Orchestrator would indicate a bug.
        """
        errors = buy_pipeline_result["errors"]
        blocking = [e for e in errors if not ("mock data" in e or "simulated" in e)]
        assert blocking == [], f"Unexpected blocking errors: {blocking}"

    def test_error_bus_contains_miner_warning(self, buy_pipeline_result):
        errors = buy_pipeline_result["errors"]
        assert any("mock data" in e or "simulated" in e for e in errors)
