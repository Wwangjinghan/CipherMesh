"""Small operator authorization boundary for the demo API.

This is deliberately not presented as OAuth.  Production-guarded mode requires
an externally supplied bearer token and fails closed when it is absent.
"""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from src.config import load_settings


async def require_operator(
    authorization: str | None = Header(default=None),
    x_operator_id: str | None = Header(default=None),
) -> str:
    settings = load_settings()
    if settings.app_env in {"development", "test"} and settings.operator_token is None:
        return x_operator_id or settings.approval_test_operators[0]

    expected = (
        settings.operator_token.get_secret_value()
        if settings.operator_token is not None
        else ""
    )
    supplied = ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "OPERATOR_UNAUTHENTICATED",
                "message": "operator authentication is required",
            },
        )
    return x_operator_id or "configured-operator"
