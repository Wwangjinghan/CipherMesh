"""Isolated recording generation, reset, counts, and request idempotency."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Coroutine
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from sqlalchemy import BigInteger, String, UniqueConstraint, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from src.agent_protocol.errors import ProtocolError
from src.agent_runtime.state import TERMINAL_STATUSES
from src.agent_runtime.store import AgentTaskRow, ApprovalRequestRow, RuntimeStore
from src.config import Settings
from src.layer2_cow.db import Base, ExecutionJobRow, get_session
from src.private_negotiation.repository import (
    AgreementArtifactRow,
    NegotiationOfferRow,
    NegotiationSessionRow,
    ResidualActionRow,
    ResidualPositionRow,
)


RECORDING_PROFILE = "demo-recording"
RECORDING_DATABASE_URL = "sqlite+aiosqlite:///data/ciphermesh-recording.sqlite"
RECORDING_RELATIVE_PATH = Path("data/ciphermesh-recording.sqlite")
RECORDING_SLOT = "current"


class RecordingStateRow(Base):
    __tablename__ = "recording_state"

    slot: Mapped[str] = mapped_column(String, primary_key=True)
    generation_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    profile: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class RecordingRequestRow(Base):
    __tablename__ = "recording_requests"
    __table_args__ = (
        UniqueConstraint(
            "generation_id", "request_kind", "idempotency_key",
            name="uq_recording_request_identity",
        ),
    )

    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    generation_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    request_kind: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    request_digest: Mapped[str] = mapped_column(String, nullable=False)
    resource_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


_REQUEST_LOCKS: dict[str, asyncio.Lock] = {}
_REQUEST_LOCKS_GUARD = asyncio.Lock()


def _canonical_digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _recording_path(settings: Settings, workspace_root: Path) -> Path:
    if settings.profile != RECORDING_PROFILE:
        raise RuntimeError("RECORDING_RESET_REFUSED: profile must be demo-recording")
    if settings.database_url != RECORDING_DATABASE_URL:
        raise RuntimeError("RECORDING_RESET_REFUSED: unexpected recording database URL")
    root = workspace_root.resolve()
    target = (root / RECORDING_RELATIVE_PATH).resolve()
    if target.parent != (root / "data").resolve() or target.name != "ciphermesh-recording.sqlite":
        raise RuntimeError("RECORDING_RESET_REFUSED: target escaped the recording data directory")
    return target


@contextmanager
def _temporary_database_url(value: str):
    previous_database = os.environ.get("DATABASE_URL")
    previous_ledger = os.environ.get("LEDGER_DB_URL")
    os.environ["DATABASE_URL"] = value
    os.environ["LEDGER_DB_URL"] = value
    try:
        yield
    finally:
        if previous_database is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database
        if previous_ledger is None:
            os.environ.pop("LEDGER_DB_URL", None)
        else:
            os.environ["LEDGER_DB_URL"] = previous_ledger


def _empty_recording_counts(connection: sqlite3.Connection) -> dict[str, int]:
    tables = {
        "tasks": "agent_tasks",
        "pending_approvals": "approval_requests",
        "sessions": "negotiation_sessions",
        "offers": "negotiation_offers",
        "agreements": "agreement_artifacts",
        "residuals": "residual_positions",
        "residual_jobs": "execution_jobs",
    }
    counts: dict[str, int] = {}
    for label, table in tables.items():
        if label == "pending_approvals":
            query = f"SELECT COUNT(*) FROM {table} WHERE status = 'PENDING'"
        elif label == "residual_jobs":
            query = (
                "SELECT COUNT(*) FROM execution_jobs "
                "WHERE router_mode = 'MOCK'"
            )
        else:
            query = f"SELECT COUNT(*) FROM {table}"
        counts[label] = int(connection.execute(query).fetchone()[0])
    return counts


def reset_recording_database(
    settings: Settings,
    *,
    workspace_root: Path,
    migration_root: Path | None = None,
) -> dict[str, Any]:
    """Move only the dedicated recording DB, migrate a fresh DB, and seed its generation."""

    root = workspace_root.resolve()
    target = _recording_path(settings, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    if target.exists():
        timestamp = datetime.now(ZoneInfo("Asia/Singapore")).strftime("%Y%m%d-%H%M%S")
        backup_dir = target.parent / "recording-backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"ciphermesh-recording-{timestamp}-{uuid.uuid4().hex[:8]}.sqlite"
        shutil.move(str(target), str(backup))

    absolute_url = f"sqlite+aiosqlite:///{target.as_posix()}"
    schema_root = (migration_root or root).resolve()
    alembic_config = Config(str(schema_root / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(schema_root / "migrations"))
    alembic_config.set_main_option("sqlalchemy.url", absolute_url)
    with _temporary_database_url(absolute_url):
        command.upgrade(alembic_config, "head")

    generation_id = str(uuid.uuid4())
    created_at = int(time.time() * 1000)
    with closing(sqlite3.connect(target)) as connection:
        connection.execute(
            "INSERT INTO recording_state(slot, generation_id, profile, created_at) "
            "VALUES (?, ?, ?, ?)",
            (RECORDING_SLOT, generation_id, RECORDING_PROFILE, created_at),
        )
        connection.commit()
        counts = _empty_recording_counts(connection)
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    if any(counts.values()):
        raise RuntimeError(f"RECORDING_RESET_FAILED: non-empty database {counts}")
    return {
        "status": "RECORDING_DATABASE_READY",
        "profile": settings.profile,
        "database": str(target),
        "backup": None if backup is None else str(backup),
        "recording_generation_id": generation_id,
        "database_revision": revision,
        "counts": counts,
    }


async def current_generation_id(*, required: bool = True) -> str | None:
    async with get_session() as session:
        row = await session.get(RecordingStateRow, RECORDING_SLOT)
    if row is None and required:
        raise ProtocolError(
            "RECORDING_NOT_INITIALIZED",
            "run reset-recording-demo before using the recording profile",
        )
    return None if row is None else row.generation_id


async def recording_counts() -> dict[str, int]:
    terminal = [item.value for item in TERMINAL_STATUSES]
    now_ms = int(time.time() * 1000)
    async with get_session() as session:
        async def count(model, *predicates) -> int:
            return int((await session.execute(select(func.count()).select_from(model).where(*predicates))).scalar_one())

        return {
            "task_count": await count(AgentTaskRow),
            "active_task_count": await count(AgentTaskRow, AgentTaskRow.status.not_in(terminal)),
            "pending_approval_count": await count(
                ApprovalRequestRow,
                ApprovalRequestRow.status == "PENDING",
                ApprovalRequestRow.expires_at > now_ms,
            ),
            "session_count": await count(NegotiationSessionRow),
            "active_session_count": await count(
                NegotiationSessionRow,
                NegotiationSessionRow.status.not_in(["SETTLED", "EXPIRED", "ABORTED"]),
            ),
            "offer_count": await count(NegotiationOfferRow),
            "agreement_count": await count(AgreementArtifactRow),
            "residual_count": await count(ResidualPositionRow),
            "residual_action_count": await count(ResidualActionRow),
            "execution_job_count": await count(ExecutionJobRow),
        }


async def _request_lock(identity: str) -> asyncio.Lock:
    async with _REQUEST_LOCKS_GUARD:
        return _REQUEST_LOCKS.setdefault(identity, asyncio.Lock())


async def create_recording_task(
    *,
    idempotency_key: str,
    payload: dict[str, Any],
    creator: Callable[..., Coroutine[Any, Any, Any]],
) -> Any:
    generation_id = await current_generation_id()
    assert generation_id is not None
    identity = f"{generation_id}:TASK:{idempotency_key}"
    request_digest = _canonical_digest(payload)
    request_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"ciphermesh:recording-request:{identity}"))
    task_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"ciphermesh:recording-task:{identity}"))
    trace_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"ciphermesh:recording-trace:{identity}"))
    lock = await _request_lock(identity)
    async with lock:
        async with get_session() as session:
            try:
                async with session.begin():
                    row = await session.get(RecordingRequestRow, request_id)
                    if row is None:
                        session.add(RecordingRequestRow(
                            request_id=request_id,
                            generation_id=generation_id,
                            request_kind="TASK",
                            idempotency_key=idempotency_key,
                            request_digest=request_digest,
                            resource_id=task_id,
                            created_at=int(time.time() * 1000),
                        ))
            except IntegrityError:
                await session.rollback()
                row = await session.get(RecordingRequestRow, request_id)
            else:
                row = await session.get(RecordingRequestRow, request_id)
            if row is not None:
                if row.request_digest != request_digest:
                    raise ProtocolError(
                        "IDEMPOTENCY_KEY_CONFLICT",
                        "idempotency key is bound to a different recording task request",
                    )
                task_id = row.resource_id

        store = RuntimeStore()
        try:
            return await store.load_state(task_id)
        except ProtocolError as exc:
            if exc.code != "TASK_NOT_FOUND":
                raise
        try:
            return await creator(task_id=task_id, trace_id=trace_id, **payload)
        except IntegrityError:
            return await store.load_state(task_id)
