"""
CipherMesh Layer 2 — Async Gateway & Ticker
=============================================
FastAPI application that exposes both the CoW order-book engine and the
BatchAuctionEngine over HTTP, and drives two independent background loops.

Background loops
----------------
_ticker()          — CoW order-book settlement (CowEngine); fires every
                     TICK_INTERVAL_SECONDS (default 60 s) per watched symbol.
cow_ticker_loop()  — drains verified intents and atomically persists the
                     BatchAuction settlement plus a non-zero ExecutionJob.
execution_worker_loop() — claims durable jobs and dispatches Mock Router
                     slices outside the Layer-2 settlement transaction.

Endpoints
---------
POST   /submit_intent            Enqueue a Layer-1 Intent for batch auction
GET    /batch_results            Recent BatchAuctionEngine results (summary)
POST   /orders                   Accept a Layer-1 InboundOrder (order-book CoW)
GET    /orders/{order_id}        Query order status
GET    /orders/{order_id}/receipts  Fill receipts for an order
POST   /settle/{symbol}          Manually trigger a CoW settlement (admin)
GET    /settlements              List recent CoW settlements
GET    /settlements/{sid}        Fetch a specific settlement
GET    /ledger/snapshot          Full ledger state dump
GET    /ledger/audit             Audit log (optional ?account= filter)
GET    /ledger/pnl/{account}     Per-account PnL statistics
GET    /health                   Liveness probe
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from ..agent_protocol.store import ArtifactStore
from ..api_surface import router as operator_console_router
from ..config import load_settings
from ..health import component_health

from ..privacy.proof_provider import (
    ProofProviderError,
    ProofReceipt,
    VerificationContext,
    get_proof_provider,
)
from .db import close_db, init_db
from .engine import BatchAuctionEngine, BatchResult, CowEngine
from .lifecycle import (
    IntentConflictError,
    IntentApprovalError,
    execution_job_detail,
    inspect_intent_replay,
    lifecycle_by_trace,
    load_unsettled_intents,
    persist_batch_and_execution_jobs,
    register_verified_intent,
    validate_coordinated_approval,
)
from .ledger import LedgerState, persist_settlement, rehydrate_ledger
from .models import Batch, InboundOrder, Intent, NetExposure, Settlement
from ..layer3_stealth.worker import ExecutionWorker, validate_execution_environment
from ..agent_runtime.api import router as agent_runtime_router
from ..coordination import router as coordination_router
from ..strategic_arena_api import router as strategic_arena_router

logger = logging.getLogger(__name__)

# ── configuration ─────────────────────────────────────────────────────────────
TICK_INTERVAL_SECONDS: float = 60.0          # CoW order-book settlement cadence
COW_TICK_SECONDS: float = 0.5                # batch-auction drain cadence
WATCHED_SYMBOLS: list[str] = ["BTC/USDT", "ETH/USDT"]

# ── singletons ────────────────────────────────────────────────────────────────
cow_engine = CowEngine()
batch_engine = BatchAuctionEngine()
ledger = LedgerState()

intent_queue: asyncio.Queue[Intent] = asyncio.Queue()


_witness_account: dict[str, str] = {}        # witness_hash → account_id
_settlements: dict[str, Settlement] = {}     # settlement_id → Settlement
_batch_results: list[BatchResult] = []       # recent BatchAuctionEngine results
_intent_submission_lock = asyncio.Lock()


# ── Layer-3 routing stub ──────────────────────────────────────────────────────

async def route_net_exposure_to_layer3(net_exposure: NetExposure, batch_id: str) -> None:
    """
    Compatibility notification after the durable ExecutionJob is committed.

    This function performs no Router, RPC, wallet, or Layer-3 network call.
    """
    if net_exposure.amount < 1e-10:
        return  # perfectly balanced — nothing to route
    logger.info(
        "layer3_stub: batch_id=%s net_side=%s net_amount=%.8f "
        "[durable execution job queued]",
        batch_id,
        net_exposure.side.value if net_exposure.side else "NONE",
        net_exposure.amount,
    )


# ── background ticker: CoW order-book (CowEngine) ─────────────────────────────

async def _ticker() -> None:
    """Periodic CoW order-book settlement for each watched symbol."""
    while True:
        await asyncio.sleep(TICK_INTERVAL_SECONDS)
        for symbol in WATCHED_SYMBOLS:
            try:
                settlement = await cow_engine.run_batch(symbol)
                _settlements[settlement.settlement_id] = settlement
                order_account_map: dict[str, str] = {}
                for match in settlement.matches:
                    for oid, wh in [
                        (match.buy_order_id,  match.buy_witness_hash),
                        (match.sell_order_id, match.sell_witness_hash),
                    ]:
                        acct = _witness_account.get(wh)
                        if acct:
                            order_account_map[oid] = acct
                ledger.apply_settlement(settlement, order_account_map)
                await persist_settlement(settlement, order_account_map)
                logger.info(
                    "_ticker: symbol=%s batch=%d matches=%d volume=%.2f",
                    symbol, settlement.batch_number,
                    settlement.total_matches, settlement.total_volume,
                )
            except Exception:
                logger.exception("_ticker: settlement failed for %s", symbol)


# ── background ticker: batch auction (BatchAuctionEngine) ─────────────────────

async def cow_ticker_loop() -> None:
    """
    High-frequency batch-auction drain loop.

    Every COW_TICK_SECONDS:
      1. Drain all Intents currently in intent_queue via get_nowait().
      2. If the drain is non-empty, form a Batch and call
         BatchAuctionEngine.run_batch().
      3. Log per-intent fill results (agent_id, side, filled, remaining).
      4. Forward any residual NetExposure to route_net_exposure_to_layer3().
    """
    while True:
        await asyncio.sleep(COW_TICK_SECONDS)

        # ── drain queue (non-blocking) ─────────────────────────────────────
        intents: list[Intent] = []
        while True:
            try:
                intents.append(intent_queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        if not intents:
            continue  # nothing to do this tick

        # ── run batch auction ──────────────────────────────────────────────
        batch = Batch(intents=intents)
        try:
            result = batch_engine.run_batch(batch)
        except Exception:
            logger.exception("cow_ticker_loop: batch auction failed batch_id=%s", batch.batch_id)
            continue

        _batch_results.append(result)

        # ── log clearing summary ───────────────────────────────────────────
        logger.info(
            "cow_ticker_loop: batch_id=%s intents=%d clearing_price=%.4f "
            "matched_volume=%.8f net_side=%s net_amount=%.8f",
            result.batch_id,
            len(intents),
            result.clearing_price,
            result.matched_volume,
            result.match_result.net_exposure.side.value
            if result.match_result.net_exposure.side else "NONE",
            result.match_result.net_exposure.amount,
        )

        # ── log per-intent fills ───────────────────────────────────────────
        for fill in result.fills:
            logger.info(
                "  fill agent=%s side=%s original=%.8f filled=%.8f "
                "remain=%.8f price=%.4f fully=%s",
                fill.agent_id,
                fill.side.value,
                fill.original_amount,
                fill.filled_amount,
                fill.remaining_amount,
                fill.fill_price,
                fill.is_fully_filled,
            )

        # ── route residual to Layer 3 ──────────────────────────────────────
        await persist_batch_and_execution_jobs(result, intents)
        await route_net_exposure_to_layer3(
            result.match_result.net_exposure, result.batch_id
        )


# ── lifespan: start / stop background tasks ───────────────────────────────────

async def execution_worker_loop() -> None:
    """Poll durable jobs; Router work is outside the settlement transaction."""
    worker = ExecutionWorker()
    while True:
        result = await worker.run_once()
        await asyncio.sleep(0.1 if result.claimed else COW_TICK_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = load_settings()
    settings.apply_compatibility_environment()
    # ── startup ───────────────────────────────────────────────────────
    try:
        provider = get_proof_provider()
    except ProofProviderError as exc:
        raise RuntimeError(
            f"proof provider configuration failed [{exc.error_code}]: "
            f"{exc.error_message}"
        ) from exc
    health = provider.health_check()
    if not health.healthy:
        raise RuntimeError(
            f"proof provider {health.provider} is not ready: {health.status}"
        )

    validate_execution_environment()
    await init_db()
    await rehydrate_ledger(ledger)
    for pending_intent in await load_unsettled_intents(include_coordinated=False):
        await intent_queue.put(pending_intent)
    logger.info("Ledger rehydrated from DB")

    ticker_task = asyncio.create_task(_ticker())
    cow_task    = asyncio.create_task(cow_ticker_loop())
    worker_task = asyncio.create_task(execution_worker_loop())
    logger.info(
        "CoW ticker started  interval=%.0fs symbols=%s",
        TICK_INTERVAL_SECONDS, WATCHED_SYMBOLS,
    )
    logger.info("Batch-auction ticker started  interval=%.2fs", COW_TICK_SECONDS)

    yield

    # ── shutdown ──────────────────────────────────────────────────────
    ticker_task.cancel()
    cow_task.cancel()
    worker_task.cancel()
    for task in (ticker_task, cow_task, worker_task):
        try:
            await task
        except asyncio.CancelledError:
            pass
    logger.info("All background tickers stopped")
    await close_db()
    logger.info("DB connection pool closed")


# ── FastAPI app ───────────────────────────────────────────────────────────────

_settings = load_settings()
app = FastAPI(
    title="CipherMesh Simulated Execution Gateway",
    description=(
        "Operator API for verifiable multi-agent coordination, human approval, "
        "proof verification, matching, and simulated execution. No real funds."
    ),
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(agent_runtime_router)
app.include_router(operator_console_router)
app.include_router(coordination_router)
app.include_router(strategic_arena_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_allowed_origins,
    allow_credentials=_settings.cors_allow_credentials,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Operator-Id"],
)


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


@app.middleware("http")
async def assign_request_trace(request: Request, call_next):
    request.state.trace_id = request.headers.get("X-Trace-ID") or str(uuid.uuid4())
    response = await call_next(request)
    response.headers["X-Trace-ID"] = request.state.trace_id
    return response


@app.exception_handler(HTTPException)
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


@app.exception_handler(RequestValidationError)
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


@app.exception_handler(Exception)
async def unhandled_error_response(request: Request, exc: Exception):
    logger.exception(
        "unhandled_request_error",
        extra={
            "trace_id": request.state.trace_id,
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


# ── batch-auction endpoints ────────────────────────────────────────────────────

@app.post("/submit_intent", status_code=202)
async def submit_intent(intent: Intent):
    """Verify first, then atomically register and enqueue a durable intent."""
    if not intent.witness_hash:
        raise HTTPException(status_code=422, detail="witness_hash is required")
    required_bindings = {
        "task_id": intent.task_id,
        "order_id": intent.order_id,
        "nonce": intent.nonce,
        "model_version": intent.model_version,
        "circuit_version": intent.circuit_version,
        "proof_expires_at": intent.proof_expires_at,
        "public_inputs": intent.public_inputs,
        "proof_receipt": intent.proof_receipt,
    }
    missing = [name for name, value in required_bindings.items() if value is None]
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "PROOF_BINDING_MISSING",
                "missing": missing,
            },
        )

    try:
        receipt = ProofReceipt.from_dict(intent.proof_receipt or {})
        expected = VerificationContext(
            task_id=intent.task_id or "",
            order_id=intent.order_id or "",
            witness_commitment=intent.witness_hash,
            public_inputs=tuple(intent.public_inputs or ()),
            model_version=intent.model_version or "",
            circuit_version=intent.circuit_version or "",
            nonce=intent.nonce or "",
            expires_at=intent.proof_expires_at or 0,
        )
        provider = get_proof_provider()
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "PROOF_RECEIPT_MALFORMED",
                "message": str(exc),
            },
        ) from exc
    except ProofProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "error_code": exc.error_code,
                "message": exc.error_message,
            },
        ) from exc

    await init_db()
    async with _intent_submission_lock:
        try:
            await validate_coordinated_approval(intent)
        except IntentApprovalError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error_code": exc.code, "message": str(exc)},
            ) from exc
        try:
            prior = await inspect_intent_replay(intent, receipt)
        except IntentConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error_code": "INTENT_CONFLICT", "message": str(exc)},
            ) from exc
        if prior is not None:
            return {
                "queued": prior.status == "VERIFIED",
                "idempotent_replay": True,
                "order_id": prior.order_id,
                "status": prior.status,
                "settlement_id": prior.settlement_id,
                "proof_verified": True,
                "proof_provider": receipt.provider,
            }

        try:
            result = await asyncio.to_thread(provider.verify, receipt, expected)
        except ProofProviderError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "error_code": exc.error_code,
                    "message": exc.error_message,
                },
            ) from exc
        if not result.valid:
            logger.warning(
                "proof_verification_rejected",
                extra={
                    "event": "proof_verification_rejected",
                    "provider": result.provider,
                    "error_code": result.error_code,
                    "task_id": intent.task_id,
                    "order_id": intent.order_id,
                },
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "error_code": result.error_code,
                    "message": result.error_message,
                },
            )
        try:
            registration = await register_verified_intent(intent, receipt, result)
        except IntentConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error_code": "INTENT_CONFLICT", "message": str(exc)},
            ) from exc
        if registration.created and not intent.coordination_batch_id:
            await intent_queue.put(intent)
    return {
        "queued":      registration.status == "VERIFIED",
        "idempotent_replay": not registration.created,
        "order_id": registration.order_id,
        "queue_size":  intent_queue.qsize(),
        "agent_id":    intent.agent_id,
        "side":        intent.side.value,
        "amount":      intent.amount,
        "limit_price": intent.limit_price,
        "proof_verified": True,
        "proof_provider": result.provider,
    }


@app.get("/batch_results")
async def list_batch_results(limit: int = Query(20, ge=1, le=200)):
    """Return summaries of recent BatchAuctionEngine runs."""
    recent = _batch_results[-limit:]

    def _summarise(r: BatchResult) -> dict:
        return {
            "batch_id":       r.batch_id,
            "clearing_price": r.clearing_price,
            "matched_volume": r.matched_volume,
            "intent_count":   len(r.fills),
            "net_side":       r.match_result.net_exposure.side.value
                              if r.match_result.net_exposure.side else None,
            "net_amount":     r.match_result.net_exposure.amount,
            "fills": [
                {
                    "agent_id":        f.agent_id,
                    "side":            f.side.value,
                    "original_amount": f.original_amount,
                    "filled_amount":   f.filled_amount,
                    "remaining_amount":f.remaining_amount,
                    "fill_price":      f.fill_price,
                    "is_fully_filled": f.is_fully_filled,
                }
                for f in r.fills
            ],
        }

    return [_summarise(r) for r in recent]


# ── CoW order-book endpoints ──────────────────────────────────────────────────

@app.get("/lifecycle/{trace_id}")
async def get_lifecycle(trace_id: str):
    await init_db()
    return await lifecycle_by_trace(trace_id)


@app.get("/agent-traces/{trace_id}")
async def get_agent_trace(trace_id: str):
    await init_db()
    return await ArtifactStore().trace_audit(trace_id)


@app.get("/execution/jobs/{job_id}")
async def get_execution_job(job_id: str):
    await init_db()
    detail = await execution_job_detail(job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="execution job not found")
    return detail


@app.get("/settlements/{settlement_id}/execution")
async def get_settlement_execution(settlement_id: str):
    from sqlalchemy import select
    from .db import ExecutionJobRow, get_session

    await init_db()
    async with get_session() as session:
        ids = (
            await session.execute(
                select(ExecutionJobRow.execution_job_id).where(
                    ExecutionJobRow.settlement_id == settlement_id
                )
            )
        ).scalars().all()
    details = [await execution_job_detail(job_id) for job_id in ids]
    return [detail for detail in details if detail is not None]


@app.get("/health")
async def health():
    return {
        "status":     "ok",
        "ts":         int(time.time() * 1000),
        "queue_size": intent_queue.qsize(),
    }


@app.get("/health/live", tags=["health"])
async def health_live():
    return {"status": "PASS", "service": "ciphermesh-api"}


@app.get("/health/ready", tags=["health"])
async def health_ready():
    settings = load_settings()
    components = await component_health(settings)
    required = {
        "database", "checkpointer", "proof_provider", "artifact_bundle",
        "execution_worker", "rag_provider",
    }
    failures = [
        name
        for name in required
        if components[name]["status"] == "FAIL"
    ]
    payload = {
        "status": "FAIL" if failures else "PASS",
        "failed_components": failures,
    }
    return JSONResponse(status_code=503 if failures else 200, content=payload)


@app.get("/health/components", tags=["health"])
async def health_components():
    return await component_health(load_settings())


@app.post("/orders", status_code=201)
async def submit_order(order: InboundOrder, account: str = Query(...)):
    """
    Accept a Layer-1 InboundOrder into the CoW order-book engine.

    Query param `account` identifies the ledger account that owns this order.
    """
    if not order.witness_hash:
        raise HTTPException(status_code=422, detail="witness_hash is required")

    _witness_account[order.witness_hash] = account
    order_id = await cow_engine.submit(order)

    return {
        "order_id":         order_id,
        "status":           "PENDING",
        "pending_in_queue": cow_engine.pending_count(order.symbol),
        "message":          f"Queued for next CoW batch on {order.symbol}",
    }


@app.get("/orders/{order_id}")
async def get_order(order_id: str):
    o = cow_engine.get_order(order_id)
    if o is None:
        raise HTTPException(status_code=404, detail="order not found")
    return o.model_dump()


@app.get("/orders/{order_id}/receipts")
async def get_receipts(order_id: str):
    return [r.model_dump() for r in cow_engine.receipts_for(order_id)]


@app.post("/settle/{symbol}")
async def trigger_settlement(symbol: str):
    """Manually trigger an immediate CoW order-book batch (admin / testing)."""
    settlement = await cow_engine.run_batch(symbol)
    _settlements[settlement.settlement_id] = settlement

    order_account_map: dict[str, str] = {}
    for match in settlement.matches:
        for oid, wh in [
            (match.buy_order_id,  match.buy_witness_hash),
            (match.sell_order_id, match.sell_witness_hash),
        ]:
            acct = _witness_account.get(wh)
            if acct:
                order_account_map[oid] = acct
    ledger.apply_settlement(settlement, order_account_map)
    await persist_settlement(settlement, order_account_map)
    return settlement.model_dump()


@app.get("/settlements")
async def list_settlements(limit: int = Query(20, ge=1, le=200)):
    return [s.model_dump() for s in list(_settlements.values())[-limit:]]


@app.get("/settlements/{settlement_id}")
async def get_settlement(settlement_id: str):
    s = _settlements.get(settlement_id)
    if s is None:
        raise HTTPException(status_code=404, detail="settlement not found")
    return s.model_dump()


# ── ledger endpoints ──────────────────────────────────────────────────────────

@app.get("/ledger/snapshot")
async def ledger_snapshot():
    return ledger.snapshot()


@app.get("/ledger/audit")
async def ledger_audit(account: Optional[str] = None, limit: int = Query(100, ge=1)):
    df   = ledger.audit_df(account=account)
    rows = df.tail(limit).to_dicts()
    return {"count": len(rows), "rows": rows}


@app.get("/ledger/pnl/{account}")
async def account_pnl(account: str):
    return ledger.pnl_stats(account)
