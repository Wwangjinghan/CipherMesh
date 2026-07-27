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
from typing import Optional

from sqlalchemy import BigInteger, Float, Integer, String, Index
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


# Index for the most common query pattern: all fills for one account
Index("ix_audit_account", AuditRow.__table__.c.account)
Index("ix_audit_settlement", AuditRow.__table__.c.settlement_id)


# ── Engine / session factory ──────────────────────────────────────────────────

_engine:  AsyncEngine | None = None
_Session: async_sessionmaker[AsyncSession] | None = None


def _db_url() -> str:
    return os.getenv("LEDGER_DB_URL", "sqlite+aiosqlite:///ledger.db")


async def init_db() -> None:
    """
    Create the engine, run CREATE TABLE IF NOT EXISTS for all ORM models,
    and initialise the module-level session factory.

    Safe to call multiple times (subsequent calls are no-ops).
    """
    global _engine, _Session
    if _engine is not None:
        return

    url = _db_url()
    _engine = create_async_engine(url, echo=False)
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    _Session = async_sessionmaker(_engine, expire_on_commit=False)
    logger.info("db: initialised  url=%s", url)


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
