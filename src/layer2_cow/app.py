"""
CipherMesh Layer 2 — Async Gateway & Ticker
=============================================
FastAPI application that exposes both the CoW order-book engine and the
BatchAuctionEngine over HTTP, and drives two independent background loops.

Background loops
----------------
_ticker()          — CoW order-book settlement (CowEngine); fires every
                     TICK_INTERVAL_SECONDS (default 60 s) per watched symbol.
cow_ticker_loop()  — Batch-auction settlement (BatchAuctionEngine); fires
                     every COW_TICK_SECONDS (default 0.5 s); drains the
                     intent_queue, runs BatchAuctionEngine, logs per-intent
                     fill results, and forwards NetExposure to the Layer-3
                     routing stub.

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
import functools
import logging
import os
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import ezkl
from fastapi import FastAPI, HTTPException, Query

from .db import close_db, init_db
from .engine import BatchAuctionEngine, BatchResult, CowEngine
from .ledger import LedgerState, persist_settlement, rehydrate_ledger
from .models import Batch, InboundOrder, Intent, NetExposure, Settlement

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

# ── ZK verification config (read once at import time) ─────────────────────────
# Set ZK_SETTINGS_PATH, ZK_VK_PATH, and ZK_SRS_PATH in the environment to
# enable proof verification at the gateway.  Leave unset to skip verification.
_ZK_SETTINGS_PATH: str | None = os.getenv("ZK_SETTINGS_PATH")
_ZK_VK_PATH:       str | None = os.getenv("ZK_VK_PATH")
_ZK_SRS_PATH:      str | None = os.getenv("ZK_SRS_PATH")


# ── LRU artifact cache ────────────────────────────────────────────────────────
# ezkl.verify() reads settings, vk, and srs from disk on every call.
# We pre-read those files into memory (keyed by path) so that concurrent
# worker threads never race on the same file handles, and cold IO is paid
# only once per unique path across the lifetime of the process.
# maxsize=4 allows up to 4 distinct (settings, vk, srs) path combinations
# before the least-recently-used entry is evicted.

@functools.lru_cache(maxsize=4)
def _read_artifact(path: str) -> bytes:
    """Return the raw bytes of *path*, cached by path string."""
    return Path(path).read_bytes()


def _verify_zk_proof_sync(proof_bytes: bytes, run_id: str) -> bool:
    """
    Write proof + cached artifact bytes to UUID-named temp files, then call
    ezkl.verify().  All temp files are cleaned up before returning.

    Runs entirely in a worker thread (via asyncio.to_thread) so the
    CPU-bound Halo2 verifier never blocks the event loop.

    Artifact IO reduction
    ─────────────────────
    settings.json (~2.5 KB) and vk.key (~75 KB) are read from disk only on
    the first call for a given path; subsequent calls serve bytes from
    _read_artifact's LRU cache.  The srs file (tens of MB) is likewise
    cached after the first load.  Each worker thread writes its own
    per-run copies so concurrent requests never share file handles.
    """
    tmp_dir = Path(os.getenv("ZK_TMP_DIR", tempfile.gettempdir()))
    proof_path    = tmp_dir / f"proof_{run_id}.json"
    settings_path = tmp_dir / f"settings_{run_id}.json"
    vk_path       = tmp_dir / f"vk_{run_id}.key"
    srs_path      = tmp_dir / f"srs_{run_id}.params"

    paths_to_clean: list[Path] = [proof_path]
    try:
        proof_path.write_bytes(proof_bytes)

        # Write cached artifact bytes to per-run temp files so ezkl sees
        # ordinary paths without competing with other concurrent workers.
        settings_path.write_bytes(_read_artifact(_ZK_SETTINGS_PATH))
        paths_to_clean.append(settings_path)

        vk_path.write_bytes(_read_artifact(_ZK_VK_PATH))
        paths_to_clean.append(vk_path)

        srs_path.write_bytes(_read_artifact(_ZK_SRS_PATH))
        paths_to_clean.append(srs_path)

        return ezkl.verify(
            proof_path=str(proof_path),
            settings_path=str(settings_path),
            vk_path=str(vk_path),
            srs_path=str(srs_path),
        )
    finally:
        for p in paths_to_clean:
            p.unlink(missing_ok=True)


async def _verify_zk_proof(proof_hex: str, agent_id: str) -> bool:
    """
    Decode *proof_hex* and verify off the event loop via asyncio.to_thread().

    Raises HTTPException(422) on bad hex or verifier error.
    Returns True/False for valid/invalid proof.
    """
    try:
        proof_bytes = bytes.fromhex(proof_hex)
    except ValueError:
        raise HTTPException(status_code=422, detail="zk_proof is not valid hex")

    run_id = uuid.uuid4().hex   # unique per call; prevents any file collision

    try:
        valid = await asyncio.to_thread(
            _verify_zk_proof_sync, proof_bytes, run_id
        )
    except Exception as exc:
        logger.exception(
            "submit_intent: ezkl.verify raised an error (agent_id=%s)", agent_id,
        )
        raise HTTPException(
            status_code=422, detail=f"ZK verification error: {exc}"
        ) from exc

    return valid


_witness_account: dict[str, str] = {}        # witness_hash → account_id
_settlements: dict[str, Settlement] = {}     # settlement_id → Settlement
_batch_results: list[BatchResult] = []       # recent BatchAuctionEngine results


# ── Layer-3 routing stub ──────────────────────────────────────────────────────

async def route_net_exposure_to_layer3(net_exposure: NetExposure, batch_id: str) -> None:
    """
    Placeholder for Layer-3 external liquidity routing.

    Called after every BatchAuctionEngine run with the residual NetExposure —
    the unmatched directional position that could not be netted internally.
    Layer 3 will route this to an external venue (e.g. a CLOB or AMM) to
    complete the fill.  For now, the stub logs the exposure and returns.
    """
    if net_exposure.amount < 1e-10:
        return  # perfectly balanced — nothing to route
    logger.info(
        "layer3_stub: batch_id=%s net_side=%s net_amount=%.8f "
        "[pending Layer-3 implementation]",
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
        await route_net_exposure_to_layer3(
            result.match_result.net_exposure, result.batch_id
        )


# ── lifespan: start / stop background tasks ───────────────────────────────────

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # ── startup ───────────────────────────────────────────────────────
    await init_db()
    await rehydrate_ledger(ledger)
    logger.info("Ledger rehydrated from DB")

    ticker_task = asyncio.create_task(_ticker())
    cow_task    = asyncio.create_task(cow_ticker_loop())
    logger.info(
        "CoW ticker started  interval=%.0fs symbols=%s",
        TICK_INTERVAL_SECONDS, WATCHED_SYMBOLS,
    )
    logger.info("Batch-auction ticker started  interval=%.2fs", COW_TICK_SECONDS)

    yield

    # ── shutdown ──────────────────────────────────────────────────────
    ticker_task.cancel()
    cow_task.cancel()
    for task in (ticker_task, cow_task):
        try:
            await task
        except asyncio.CancelledError:
            pass
    logger.info("All background tickers stopped")
    await close_db()
    logger.info("DB connection pool closed")


# ── FastAPI app ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="CipherMesh CoW Gateway",
    description="Coincidence-of-Wants dark-pool execution layer",
    version="0.2.0",
    lifespan=lifespan,
)


# ── batch-auction endpoints ────────────────────────────────────────────────────

@app.post("/submit_intent", status_code=202)
async def submit_intent(intent: Intent):
    """
    Enqueue a Layer-1 Intent for the next batch-auction tick.

    If the intent carries a zk_proof AND the ZK artifact env vars are set
    (ZK_SETTINGS_PATH, ZK_VK_PATH, ZK_SRS_PATH), the proof is verified via
    ezkl.verify() before queuing.  Invalid proofs are rejected with 403.
    If env vars are absent the ZK gate is skipped (useful during development).
    """
    if not intent.witness_hash:
        raise HTTPException(status_code=422, detail="witness_hash is required")

    # ── ZK proof verification gate ────────────────────────────────────────
    if intent.zk_proof is not None:
        if not (_ZK_SETTINGS_PATH and _ZK_VK_PATH and _ZK_SRS_PATH):
            logger.warning(
                "submit_intent: zk_proof present but ZK env vars not set — "
                "skipping verification (agent_id=%s)", intent.agent_id,
            )
        else:
            if not (
                Path(_ZK_SETTINGS_PATH).is_file()
                and Path(_ZK_VK_PATH).is_file()
                and Path(_ZK_SRS_PATH).is_file()
            ):
                raise HTTPException(
                    status_code=503,
                    detail="ZK artifact files not found — server misconfiguration",
                )

            # ezkl.verify() is CPU-bound (Halo2); runs in a thread pool so
            # the event loop stays free for other requests during verification.
            # Each call gets a UUID-named temp file — no concurrent collisions.
            valid = await _verify_zk_proof(intent.zk_proof, intent.agent_id)

            if not valid:
                logger.warning(
                    "submit_intent: ZK proof invalid — intent rejected (agent_id=%s)", intent.agent_id,
                )
                raise HTTPException(status_code=403, detail="ZK proof verification failed")

            logger.info(
                "submit_intent: ZK proof verified OK (agent_id=%s)", intent.agent_id,
            )

    await intent_queue.put(intent)
    return {
        "queued":      True,
        "queue_size":  intent_queue.qsize(),
        "agent_id":    intent.agent_id,
        "side":        intent.side.value,
        "amount":      intent.amount,
        "limit_price": intent.limit_price,
        "zk_verified": intent.zk_proof is not None and bool(_ZK_SETTINGS_PATH and _ZK_VK_PATH and _ZK_SRS_PATH),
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

@app.get("/health")
async def health():
    return {
        "status":     "ok",
        "ts":         int(time.time() * 1000),
        "queue_size": intent_queue.qsize(),
    }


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
