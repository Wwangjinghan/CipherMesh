from __future__ import annotations

import asyncio
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from src.agent_runtime.store import AgentTaskRow
from src.config import ENV_FIELDS, clear_settings_cache, load_settings
from src.layer2_cow.application import create_app
from src.layer2_cow.db import close_db, get_session
from src.private_negotiation.repository import (
    AgreementArtifactRow,
    NegotiationEventRow,
    NegotiationOfferRow,
    NegotiationSessionRow,
)
from src.recording import (
    RECORDING_SLOT,
    RecordingRequestRow,
    RecordingStateRow,
    reset_recording_database,
)


ROOT = Path(__file__).resolve().parents[1]


def run(value):
    return asyncio.run(value)


async def _seed_generation(generation_id: str = "recording-generation-test") -> None:
    async with get_session() as session:
        async with session.begin():
            session.add(RecordingStateRow(
                slot=RECORDING_SLOT,
                generation_id=generation_id,
                profile="demo-recording",
                created_at=1_787_451_600_000,
            ))


@pytest.fixture
def recording_client(monkeypatch, tmp_path):
    original = {
        key: os.environ.get(key)
        for key in [*ENV_FIELDS, "CIPHERMESH_PROFILE"]
    }
    run(close_db())
    clear_settings_cache()
    monkeypatch.setenv("CIPHERMESH_PROFILE", "demo-recording")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "DATABASE_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'recording-api.db').as_posix()}",
    )
    with TestClient(create_app()) as client:
        run(_seed_generation())
        yield client
    run(close_db())
    clear_settings_cache()
    for key, prior in original.items():
        if prior is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = prior


def test_reset_isolated_database_is_empty_and_rotates_generation(tmp_path):
    settings = load_settings("demo-recording", environ={})
    development = tmp_path / ".runtime" / "ciphermesh-demo.db"
    development.parent.mkdir(parents=True)
    development.write_bytes(b"development-data-must-survive")

    first = reset_recording_database(
        settings,
        workspace_root=tmp_path,
        migration_root=ROOT,
    )
    recording = tmp_path / "data" / "ciphermesh-recording.sqlite"
    assert recording.is_file()
    assert first["database_revision"] == "0006_recording_mode"
    assert set(first["counts"].values()) == {0}
    assert development.read_bytes() == b"development-data-must-survive"

    second = reset_recording_database(
        settings,
        workspace_root=tmp_path,
        migration_root=ROOT,
    )
    assert second["recording_generation_id"] != first["recording_generation_id"]
    assert Path(second["backup"]).is_file()
    assert set(second["counts"].values()) == {0}
    assert development.read_bytes() == b"development-data-must-survive"
    with sqlite3.connect(recording) as connection:
        assert connection.execute("SELECT COUNT(*) FROM agent_tasks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM approval_requests").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM negotiation_sessions").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM negotiation_offers").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM agreement_artifacts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM execution_jobs").fetchone()[0] == 0


def test_reset_refuses_non_recording_profile_or_database(tmp_path):
    with pytest.raises(RuntimeError, match="profile must be demo-recording"):
        reset_recording_database(
            load_settings("demo-offline", environ={}),
            workspace_root=tmp_path,
            migration_root=ROOT,
        )
    unsafe = load_settings(
        "demo-recording",
        environ={"DATABASE_URL": "sqlite+aiosqlite:///data/not-recording.sqlite"},
    )
    with pytest.raises(RuntimeError, match="unexpected recording database URL"):
        reset_recording_database(
            unsafe,
            workspace_root=tmp_path,
            migration_root=ROOT,
        )


def test_initial_overview_is_backend_authoritative_and_empty(recording_client):
    response = recording_client.get("/api/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["operational"] == {
        **body["operational"],
        "profile": "demo-recording",
        "runtime_status": "READY",
        "negotiation_status": "READY",
        "verification_status": "READY",
        "pending_approval_count": 0,
        "active_task_count": 0,
        "active_session_count": 0,
        "proof_provider": "fixture",
        "router_provider": "mock",
        "research_provider": "offline",
        "testnet_deployment_status": "NOT_DEPLOYED",
        "recording_generation_id": "recording-generation-test",
        "audit_trail_enabled": True,
    }
    assert body["recent_tasks"] == []
    assert body["task_counts"] == {}


def test_recording_task_request_is_idempotent_and_backend_generated(recording_client):
    headers = {"Idempotency-Key": "recording-click-one"}
    first = recording_client.post(
        "/api/recording/tasks",
        headers=headers,
        json={"deterministic_seed": 17},
    )
    second = recording_client.post(
        "/api/recording/tasks",
        headers=headers,
        json={"deterministic_seed": 17},
    )
    assert first.status_code == second.status_code == 200
    task_id = first.json()["task_id"]
    assert task_id == second.json()["task_id"]
    assert task_id != "task-123"
    uuid.UUID(task_id)

    async def counts():
        async with get_session() as session:
            return (
                int((await session.execute(select(func.count()).select_from(AgentTaskRow))).scalar_one()),
                int((await session.execute(select(func.count()).select_from(RecordingRequestRow))).scalar_one()),
            )

    assert run(counts()) == (1, 1)
    conflict = recording_client.post(
        "/api/recording/tasks",
        headers=headers,
        json={"deterministic_seed": 29},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error_code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_concurrent_recording_task_requests_create_one_task(recording_client):
    def submit(_index: int):
        return recording_client.post(
            "/api/recording/tasks",
            headers={"Idempotency-Key": "recording-concurrent-click"},
            json={"deterministic_seed": 17},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(submit, range(2)))
    assert {item.status_code for item in responses} == {200}
    assert len({item.json()["task_id"] for item in responses}) == 1

    async def count_tasks():
        async with get_session() as session:
            return int((await session.execute(
                select(func.count()).select_from(AgentTaskRow)
            )).scalar_one())

    assert run(count_tasks()) == 1


def test_recording_generation_scopes_private_negotiation_bootstrap(recording_client):
    first = recording_client.post(
        "/api/negotiations/demo",
        json={"deterministic_seed": 17},
    )
    repeat = recording_client.post(
        "/api/negotiations/demo",
        json={"deterministic_seed": 17},
    )
    assert first.status_code == repeat.status_code == 200
    first_view = first.json()
    assert repeat.json()["session"]["session_id"] == first_view["session"]["session_id"]
    assert first_view["agreement"]["agreed_quantity"] == "80"
    assert first_view["settlement"]["status"] == "SETTLED"
    assert first_view["residual"]["side"] == "BUY"
    assert first_view["residual"]["quantity"] == "20"
    assert first_view["residual"]["owner_agent_id"] == "alice-agent"
    assert first_view["execution_jobs"] == []

    async def switch_generation_and_counts():
        async with get_session() as session:
            async with session.begin():
                await session.execute(update(RecordingStateRow).values(
                    generation_id="recording-generation-next",
                ))
            return (
                int((await session.execute(select(func.count()).select_from(NegotiationSessionRow))).scalar_one()),
                int((await session.execute(select(func.count()).select_from(NegotiationOfferRow))).scalar_one()),
                int((await session.execute(select(func.count()).select_from(AgreementArtifactRow))).scalar_one()),
                int((await session.execute(select(func.count()).select_from(NegotiationEventRow))).scalar_one()),
            )

    assert run(switch_generation_and_counts())[:3] == (1, 2, 1)
    current = recording_client.post(
        "/api/negotiations/demo",
        json={"deterministic_seed": 17},
    )
    assert current.status_code == 200, current.text
    assert current.json()["session"]["session_id"] != first_view["session"]["session_id"]

