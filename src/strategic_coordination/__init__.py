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
from .protocol import DelegationMandateV1, IntentReservationRequest, mandate_digest
from .resource_ledger import InMemoryResourceLedger, ReservationState
from .safety import allocate_governed_with_resource_safety
from .safety_fixtures import run_finalist_safety_demo
from .conditional_fixtures import run_finalist_conditional_demo

__all__ = [
    "AgentProposal",
    "AllocationLine",
    "AllocationResult",
    "MarketContext",
    "MechanismConfig",
    "SandboxMandate",
    "DelegationMandateV1",
    "IntentReservationRequest",
    "InMemoryResourceLedger",
    "ReservationState",
    "allocate_governed_strategic",
    "allocate_price_only_baseline",
    "allocate_governed_with_resource_safety",
    "finalist_scenario",
    "run_finalist_demo",
    "run_finalist_safety_demo",
    "run_finalist_conditional_demo",
    "mandate_digest",
]
