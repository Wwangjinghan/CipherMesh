"""Session-scoped validation helpers."""

from __future__ import annotations

from .domain import NegotiationError
from .schemas import NegotiationSessionV1, SessionParticipantV1


def require_active_session(session: NegotiationSessionV1, *, now_ms: int) -> None:
    if now_ms >= session.deadline:
        raise NegotiationError("NEGOTIATION_SESSION_EXPIRED", "negotiation session has expired")
    if session.status.value in {"EXPIRED", "ABORTED", "SETTLED"}:
        raise NegotiationError(
            "NEGOTIATION_SESSION_NOT_ACTIVE",
            f"session is {session.status.value.lower()}",
        )


def validate_participant_scope(
    session: NegotiationSessionV1,
    participant: SessionParticipantV1,
    *,
    now_ms: int,
) -> None:
    require_active_session(session, now_ms=now_ms)
    if participant.session_id != session.session_id:
        raise NegotiationError("CROSS_SESSION_ARTIFACT", "participant belongs to another session")
    if participant.compatibility_tag != session.compatibility_tag:
        raise NegotiationError("COMPATIBILITY_TAG_MISMATCH", "participant compatibility tag differs")
    if now_ms >= participant.deadline:
        raise NegotiationError("PARTICIPANT_AUTHORITY_EXPIRED", "participant authority has expired")

