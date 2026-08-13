from .state import AgentState, MarketData, AccountState, TradeIntent, StrategySignal

__all__ = ["AgentState", "MarketData", "AccountState", "TradeIntent", "StrategySignal"]
"""Deprecated Layer-1 skeleton.

Kept only for state-schema compatibility. New development uses
``src.agent_runtime`` with reusable capabilities from ``src.agents``.
"""

__deprecated__ = True
__replacement__ = "src.agent_runtime"
