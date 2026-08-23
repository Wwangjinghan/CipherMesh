"""
src/layer2_cow/db.py
─────────────────────
SQLAlchemy async persistence layer for the CoW ledger.

Schema
──────
  settlements  — one row per Settlement (header metadata only)
  audit_log    — one row per (account × MatchedPair) fill event

Both tables are append-only.  The ledger reconstructs its in-memory
state from audit_log on startup via rehydrate_ledger().

Engine
──────
A single module-level AsyncEngine is created lazily by init_db().
The engine and session factory are module globals so every caller
in the same process shares the connection pool.

DB path
───────
Controlled by the LEDGER_DB_URL env var (default: sqlite+aiosqlite:///ledger.db).
Set it to "sqlite+aiosqlite:///:memory:" in tests.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    inspect,
    text,
)
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

logger = logging.getLogger(__name__)

# ── ORM models ────────────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


class SettlementRow(Base):
    """
    One row per CoW Settlement — header metadata only.
    Individual fills are stored in AuditRow.
    """
    __tablename__ = "settlements"

    settlement_id: Mapped[str]   = mapped_column(String,     primary_key=True)
    batch_number:  Mapped[int]   = mapped_column(BigInteger)
    symbol:        Mapped[str]   = mapped_column(String)
    total_volume:  Mapped[float] = mapped_column(Float)
    total_matches: Mapped[int]   = mapped_column(BigInteger)
    settled_at:    Mapped[int]   = mapped_column(BigInteger)  # Unix-ms


class AuditRow(Base):
    """
    One row per (account × MatchedPair) fill event inside a Settlement.
    Mirrors the dict appended to LedgerState._audit_log.
    """
    __tablename__ = "audit_log"

    # Integer (not BigInteger) is required for SQLite ROWID autoincrement
    id:            Mapped[int]   = mapped_column(Integer,    primary_key=True)
    ts_ms:         Mapped[int]   = mapped_column(BigInteger)
    settlement_id: Mapped[str]   = mapped_column(String)
    match_id:      Mapped[str]   = mapped_column(String)
    account:       Mapped[str]   = mapped_column(String)
    symbol:        Mapped[str]   = mapped_column(String)
    side:          Mapped[str]   = mapped_column(String)      # "BUY" | "SELL"
    price:         Mapped[float] = mapped_column(Float)
    quantity:      Mapped[float] = mapped_column(Float)
    notional:      Mapped[float] = mapped_column(Float)
    surplus:       Mapped[float] = mapped_column(Float)


class ProcessedIntentRow(Base):
    """Verified Layer-1 intent and durable replay boundary."""

    __tablename__ = "processed_intents"
    __table_args__ = (
        UniqueConstraint("proof_digest", name="uq_intent_proof_digest"),
        UniqueConstraint("nonce", name="uq_intent_nonce"),
        UniqueConstraint("task_id", "order_id", name="uq_intent_task_order"),
    )

    order_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String, nullable=False)
    proof_digest: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    nonce: Mapped[str] = mapped_column(String, nullable=False)
    witness_commitment: Mapped[str] = mapped_column(String, nullable=False)
    model_version: Mapped[str] = mapped_column(String, nullable=False)
    circuit_version: Mapped[str] = mapped_column(String, nullable=False)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    side: Mapped[str] = mapped_column(String, nullable=False)
    amount: Mapped[str] = mapped_column(String, nullable=False)
    limit_price: Mapped[str] = mapped_column(String, nullable=False)
    originating_principal_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    approval_request_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    approval_digest: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    coordination_batch_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    intent_json: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    expires_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    verification_result: Mapped[str] = mapped_column(String, nullable=False)
    settlement_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="VERIFIED")


class BatchSettlementRow(Base):
    """Durable BatchAuction result; created atomically with its outbox job."""

    __tablename__ = "batch_settlements"

    settlement_id: Mapped[str] = mapped_column(String, primary_key=True)
    trace_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    clearing_price: Mapped[str] = mapped_column(String, nullable=False)
    matched_volume: Mapped[str] = mapped_column(String, nullable=False)
    net_side: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    net_quantity: Mapped[str] = mapped_column(String, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    settled_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ExecutionJobRow(Base):
    """Transactional outbox row consumed by the Layer-3 worker."""

    __tablename__ = "execution_jobs"
    __table_args__ = (
        UniqueConstraint(
            "settlement_id", "symbol", "side", name="uq_job_settlement_exposure"
        ),
    )

    execution_job_id: Mapped[str] = mapped_column(String, primary_key=True)
    settlement_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    side: Mapped[str] = mapped_column(String, nullable=False)
    net_quantity: Mapped[str] = mapped_column(String, nullable=False)
    constraints_json: Mapped[str] = mapped_column(Text, nullable=False)
    router_mode: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_attempt_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_error_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    claimed_by: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    claim_expires_at: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    completed_at: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ExecutionSliceRow(Base):
    __tablename__ = "execution_slices"
    __table_args__ = (
        UniqueConstraint(
            "execution_job_id", "sequence", name="uq_slice_job_sequence"
        ),
        UniqueConstraint("idempotency_key", name="uq_slice_idempotency_key"),
    )

    slice_id: Mapped[str] = mapped_column(String, primary_key=True)
    execution_job_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    side: Mapped[str] = mapped_column(String, nullable=False)
    quantity: Mapped[str] = mapped_column(String, nullable=False)
    scheduled_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    address_ref: Mapped[str] = mapped_column(String, nullable=False)
    route_config_json: Mapped[str] = mapped_column(Text, nullable=False)
    plan_version: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    router_receipt_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ExecutionAttemptRow(Base):
    __tablename__ = "execution_attempts"

    attempt_id: Mapped[str] = mapped_column(String, primary_key=True)
    execution_job_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    slice_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    completed_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ExecutionReceiptRow(Base):
    """Mock router's durable idempotency result."""

    __tablename__ = "execution_receipts"

    receipt_id: Mapped[str] = mapped_column(String, primary_key=True)
    execution_job_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    slice_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    router: Mapped[str] = mapped_column(String, nullable=False)
    router_receipt_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    executed_quantity: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class OnchainSettlementJobRow(Base):
    """Immutable Sepolia DvP plan plus its durable outbox state.

    Signatures are public authorization artifacts. Private keys are never
    accepted by this model or any HTTP schema.
    """

    __tablename__ = "onchain_settlement_jobs"
    __table_args__ = (
        UniqueConstraint(
            "chain_id", "contract_address", "settlement_id", "plan_digest",
            name="uq_onchain_settlement_identity",
        ),
    )

    onchain_job_id: Mapped[str] = mapped_column(String, primary_key=True)
    settlement_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    chain_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    network: Mapped[str] = mapped_column(String, nullable=False)
    contract_address: Mapped[str] = mapped_column(String, nullable=False)
    plan_digest: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    buyer_address: Mapped[str] = mapped_column(String, nullable=False)
    seller_address: Mapped[str] = mapped_column(String, nullable=False)
    buyer_signature: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    seller_signature: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_attempt_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    claimed_by: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    claim_expires_at: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    tx_hash: Mapped[Optional[str]] = mapped_column(String, nullable=True, unique=True)
    tx_nonce: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    last_error_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    submitted_at: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    confirmed_at: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class OnchainSettlementAttemptRow(Base):
    __tablename__ = "onchain_settlement_attempts"

    attempt_id: Mapped[str] = mapped_column(String, primary_key=True)
    onchain_job_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    completed_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    tx_hash: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class OnchainSettlementReceiptRow(Base):
    __tablename__ = "onchain_settlement_receipts"

    receipt_id: Mapped[str] = mapped_column(String, primary_key=True)
    onchain_job_id: Mapped[str] = mapped_column(
        String, nullable=False, unique=True, index=True
    )
    tx_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    chain_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    block_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    block_timestamp: Mapped[int] = mapped_column(BigInteger, nullable=False)
    confirmations: Mapped[int] = mapped_column(Integer, nullable=False)
    event_log_index: Mapped[int] = mapped_column(Integer, nullable=False)
    event_json: Mapped[str] = mapped_column(Text, nullable=False)
    balance_deltas_json: Mapped[str] = mapped_column(Text, nullable=False)
    plan_digest: Mapped[str] = mapped_column(String, nullable=False)
    reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


# Index for the most common query pattern: all fills for one account
Index("ix_audit_account", AuditRow.__table__.c.account)
Index("ix_audit_settlement", AuditRow.__table__.c.settlement_id)


# ── Engine / session factory ──────────────────────────────────────────────────

_engine:  AsyncEngine | None = None
_Session: async_sessionmaker[AsyncSession] | None = None
MIGRATION_HEAD = "0006_recording_mode"


def _db_url() -> str:
    return os.getenv(
        "DATABASE_URL",
        os.getenv("LEDGER_DB_URL", "sqlite+aiosqlite:///ledger.db"),
    )


def _register_all_models() -> None:
    """Import every ORM module before schema inspection or development bootstrap."""
    import src.agent_protocol.store  # noqa: F401
    import src.agent_runtime.store  # noqa: F401
    import src.private_negotiation.repository  # noqa: F401
    import src.recording  # noqa: F401


async def schema_status() -> dict[str, Any]:
    """Return safe migration state without exposing the database URL."""
    if _engine is None:
        return {
            "connected": False,
            "migration_version": None,
            "expected_version": MIGRATION_HEAD,
            "missing_tables": [],
        }
    _register_all_models()
    async with _engine.connect() as conn:
        tables = set(
            await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())
        )
        version = None
        if "alembic_version" in tables:
            version = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one_or_none()
    expected = set(Base.metadata.tables)
    return {
        "connected": True,
        "migration_version": version,
        "expected_version": MIGRATION_HEAD,
        "missing_tables": sorted(expected - tables),
    }


async def init_db() -> None:
    """
    Create the engine, run CREATE TABLE IF NOT EXISTS for all ORM models,
    and initialise the module-level session factory.

    Safe to call multiple times (subsequent calls are no-ops).
    """
    global _engine, _Session
    if _engine is not None:
        return

    _register_all_models()
    url = _db_url()
    _engine = create_async_engine(url, echo=False)
    environment = os.getenv("APP_ENV", "development").strip().lower()
    if environment != "production":
        async with _engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    else:
        status = await schema_status()
        if (
            status["migration_version"] != MIGRATION_HEAD
            or status["missing_tables"]
        ):
            await _engine.dispose()
            _engine = None
            raise RuntimeError(
                "production database is not at the required migration head; "
                "run `alembic upgrade head` before startup"
            )

    _Session = async_sessionmaker(_engine, expire_on_commit=False)
    logger.info("db: initialised")


def get_session() -> AsyncSession:
    """Return a new AsyncSession.  Caller must use it as an async context manager."""
    if _Session is None:
        raise RuntimeError("init_db() has not been awaited yet")
    return _Session()


async def close_db() -> None:
    """Dispose the engine (called on app shutdown)."""
    global _engine, _Session
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _Session = None
        logger.info("db: connection pool disposed")
