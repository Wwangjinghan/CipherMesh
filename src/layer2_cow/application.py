"""FastAPI composition root for the simulated Layer 2 gateway.

Business endpoints and background lifecycle wiring live in ``gateway``.  This
module owns only application assembly, cross-cutting HTTP behavior, and router
registration so importing an endpoint module does not implicitly define the
whole service.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..agent_runtime.api import router as agent_runtime_router
from ..api_surface import router as operator_console_router
from ..config import load_settings
from ..coordination import router as coordination_router
from ..private_negotiation.api import router as private_negotiation_router
from ..strategic_arena_api import router as strategic_arena_router
from ..testnet.api import router as testnet_router
from .gateway import lifespan, router as gateway_router

logger = logging.getLogger(__name__)


def _error_payload(
    request: Request,
    *,
    error_code: str,
    message: str,
    retryable: bool,
    details: dict | list | None = None,
) -> dict:
    return {
        "error_code": error_code,
        "message": message,
        "trace_id": getattr(request.state, "trace_id", str(uuid.uuid4())),
        "retryable": retryable,
        "details": details or {},
    }


def create_app() -> FastAPI:
    """Build the API without changing any existing path or lifecycle rule."""
    settings = load_settings()
    application = FastAPI(
        title="CipherMesh Simulated Execution Gateway",
        description=(
            "Operator API for verifiable multi-agent coordination, human approval, "
            "proof verification, matching, and simulated execution. No real funds."
        ),
        version="0.2.0",
        lifespan=lifespan,
    )
    application.include_router(agent_runtime_router)
    application.include_router(operator_console_router)
    application.include_router(coordination_router)
    application.include_router(private_negotiation_router)
    application.include_router(strategic_arena_router)
    application.include_router(testnet_router)
    application.include_router(gateway_router)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Operator-Id",
        ],
    )

    @application.middleware("http")
    async def assign_request_trace(request: Request, call_next):
        request.state.trace_id = request.headers.get("X-Trace-ID") or str(uuid.uuid4())
        response = await call_next(request)
        response.headers["X-Trace-ID"] = request.state.trace_id
        return response

    @application.exception_handler(HTTPException)
    async def http_error_response(request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(
                request,
                error_code=str(detail.get("error_code", "HTTP_ERROR")),
                message=str(detail.get("message", exc.detail)),
                retryable=exc.status_code >= 500,
                details={
                    key: value
                    for key, value in detail.items()
                    if key not in {"error_code", "message"}
                },
            ),
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_response(request: Request, exc: RequestValidationError):
        safe_details = [
            {
                "location": [str(item) for item in error["loc"]],
                "type": error["type"],
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                request,
                error_code="REQUEST_VALIDATION_FAILED",
                message="request did not match the API schema",
                retryable=False,
                details=safe_details,
            ),
        )

    @application.exception_handler(Exception)
    async def unhandled_error_response(request: Request, exc: Exception):
        logger.exception(
            "unhandled_request_error",
            extra={
                "trace_id": getattr(request.state, "trace_id", "unassigned"),
                "error_type": type(exc).__name__,
            },
        )
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                request,
                error_code="INTERNAL_ERROR",
                message="internal request failed",
                retryable=False,
            ),
        )

    return application
