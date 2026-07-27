"""
Layer 1 — LangGraph orchestration skeleton.
Node stubs are wired together; implementations live in nodes/.
"""

from langgraph.graph import StateGraph, END

from .state import AgentState
from .nodes.market_data import fetch_market_data
from .nodes.account import fetch_account_state
from .nodes.strategy import run_strategies
from .nodes.decision import make_decision


def _should_execute(state: AgentState) -> str:
    """Conditional edge: proceed to execution layer only when there's an intent."""
    if state.get("errors"):
        return "error"
    if state.get("has_actionable_intent"):
        return "execute"
    return END


def build_graph() -> StateGraph:
    graph = StateGraph(AgentState)

    # Register nodes
    graph.add_node("fetch_market_data", fetch_market_data)
    graph.add_node("fetch_account_state", fetch_account_state)
    graph.add_node("run_strategies", run_strategies)
    graph.add_node("make_decision", make_decision)

    # Entry point: fetch market data and account state in parallel
    graph.set_entry_point("fetch_market_data")
    graph.add_edge("fetch_market_data", "fetch_account_state")
    graph.add_edge("fetch_account_state", "run_strategies")
    graph.add_edge("run_strategies", "make_decision")

    # Conditional exit: route to Layer 2 executor or end the cycle
    graph.add_conditional_edges(
        "make_decision",
        _should_execute,
        {"execute": END, "error": END, END: END},  # Layer 2 hook replaces END
    )

    return graph.compile()


# Module-level compiled graph (import and invoke from runner scripts)
layer1_graph = build_graph()
