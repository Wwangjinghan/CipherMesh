"""
DAG assembly for the Bollinger-Band multi-agent pipeline.

                    ┌──────────────┐
                    │  Miner_Agent │  (fetch / simulate prices)
                    └──────┬───────┘
                           │ prices, current_price
                    ┌──────▼───────┐
                    │  Alpha_Agent │  (BB calculation → signal)
                    └──────┬───────┘
                           │ signal, bands
                    ┌──────▼───────┐
                    │  Risk_Agent  │  (notional cap, SL/TP)
                    └──────┬───────┘
                           │ risk report
                    ┌──────▼───────┐
                    │ Orchestrator │  (final order JSON or None)
                    └─────────────-┘
"""

from __future__ import annotations

from langgraph.graph import StateGraph, END

from .state import PipelineState
from .miner import miner_agent
from .alpha import alpha_agent
from .risk import risk_agent
from .orchestrator import orchestrator


def build_graph() -> StateGraph:
    g = StateGraph(PipelineState)

    g.add_node("Miner_Agent",  miner_agent)
    g.add_node("Alpha_Agent",  alpha_agent)
    g.add_node("Risk_Agent",   risk_agent)
    g.add_node("Orchestrator", orchestrator)

    g.set_entry_point("Miner_Agent")
    g.add_edge("Miner_Agent",  "Alpha_Agent")
    g.add_edge("Alpha_Agent",  "Risk_Agent")
    g.add_edge("Risk_Agent",   "Orchestrator")
    g.add_edge("Orchestrator", END)

    return g.compile()


# ── convenience wrapper ───────────────────────────────────────────────────────

def run_pipeline(
    symbol: str = "BTC/USDT",
    exchange: str = "binance",
    total_equity: float = 10_000.0,
    risk_cap: float = 0.10,
    bb_window: int = 20,
    bb_std: float = 2.0,
) -> PipelineState:
    """
    Execute the full DAG and return the terminal state.

    Usage
    -----
    from src.agents import run_pipeline
    result = run_pipeline(symbol="BTC/USDT", total_equity=50_000)
    print(result["final_order"])
    """
    initial: PipelineState = {
        # Config
        "symbol":       symbol,
        "exchange":     exchange,
        "total_equity": total_equity,
        "risk_cap":     risk_cap,
        "bb_window":    bb_window,
        "bb_std":       bb_std,
        # Miner (to be filled)
        "prices":        [],
        "current_price": 0.0,
        "fetched_at":    0,
        # Alpha (to be filled)
        "bands":         None,
        "signal":        "HOLD",
        "signal_reason": "",
        # Risk (to be filled)
        "risk":          None,
        # Orchestrator (to be filled)
        "final_order":   None,
        "witness":       None,
        # Error bus
        "errors":        [],
    }

    graph = build_graph()
    return graph.invoke(initial)
