"""Deterministic, side-effect-free P2-A strategic allocation sandbox."""

from .fixtures import finalist_scenario, run_finalist_demo
from .mechanism import (
    allocate_governed_strategic,
    allocate_price_only_baseline,
)
from .models import (
    AgentProposal,
    AllocationLine,
    AllocationResult,
    MarketContext,
    MechanismConfig,
    SandboxMandate,
)

__all__ = [
    "AgentProposal",
    "AllocationLine",
    "AllocationResult",
    "MarketContext",
    "MechanismConfig",
    "SandboxMandate",
    "allocate_governed_strategic",
    "allocate_price_only_baseline",
    "finalist_scenario",
    "run_finalist_demo",
]
