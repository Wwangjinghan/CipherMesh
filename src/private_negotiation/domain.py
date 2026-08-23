"""Domain constants and errors for the private negotiation bounded context."""

from __future__ import annotations

from enum import Enum


SCHEMA_VERSION = "1"
PROOF_MODE = "FIXTURE"
ZK_STATUS = "SIMULATED"
REAL_ZK_NEGOTIATION = False


class SessionStatus(str, Enum):
    OPEN = "OPEN"
    PROPOSING = "PROPOSING"
    COMMITTED = "COMMITTED"
    VALIDATED = "VALIDATED"
    AGREED = "AGREED"
    SETTLED = "SETTLED"
    EXPIRED = "EXPIRED"
    ABORTED = "ABORTED"


class ParticipantRole(str, Enum):
    BUYER = "BUYER"
    SELLER = "SELLER"


class ResidualStatus(str, Enum):
    RETURNED_TO_ORIGINATING_AGENT = "RETURNED_TO_ORIGINATING_AGENT"
    CONTINUING_NEGOTIATION = "CONTINUING_NEGOTIATION"
    DIRECT_ROUTE_REQUESTED = "DIRECT_ROUTE_REQUESTED"
    DELEGATED_TO_EDGE = "DELEGATED_TO_EDGE"
    CARRIED_FORWARD = "CARRIED_FORWARD"
    CANCELLED = "CANCELLED"


class ResidualAction(str, Enum):
    CONTINUE_NEGOTIATION = "CONTINUE_NEGOTIATION"
    DIRECT_ROUTE_MOCK = "DIRECT_ROUTE_MOCK"
    DELEGATE_EDGE_EXECUTION_MOCK = "DELEGATE_EDGE_EXECUTION_MOCK"
    CARRY_FORWARD = "CARRY_FORWARD"
    CANCEL = "CANCEL"


class FillPolicy(str, Enum):
    PARTIAL_FINAL = "PARTIAL_FINAL"
    ALL_OR_NONE = "ALL_OR_NONE"


class NegotiationError(Exception):
    """Structured fail-closed protocol error."""

    def __init__(self, code: str, message: str, *, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code

