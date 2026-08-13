from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from src.config import Settings, load_settings
from src.demo import run_demo
from src.layer2_cow.db import Base, close_db, init_db


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_engine():
    asyncio.run(close_db())
    yield
    asyncio.run(close_db())


def test_configuration_profiles_and_public_summary_are_secret_free():
    offline = load_settings("demo-offline", environ={})
    real = load_settings("demo-real-zk", environ={})
    test = load_settings("test", environ={})
    assert offline.proof_provider == "fixture"
    assert real.proof_provider == "ezkl"
    assert test.database_url.endswith(":memory:")
    secret = Settings(
        profile="demo-offline",
        llm_api_key="private-value",
        operator_token="operator-private",
    )
    rendered = json.dumps(secret.public_summary())
    assert "private-value" not in rendered
    assert "operator-private" not in rendered
    assert "private-value" not in repr(secret)


@pytest.mark.parametrize(
    "overrides",
    [
        {"EXECUTION_ROUTER": "live"},
        {"SIMULATED_FUNDS_ONLY": "false"},
        {
            "CORS_ALLOWED_ORIGINS": "*",
        },
        {
            "RESEARCH_MODE": "llm",
            "LLM_BASE_URL": "https://example.invalid",
        },
    ],
)
def test_invalid_security_configuration_fails_closed(overrides):
    with pytest.raises((ValidationError, ValueError)):
        load_settings("demo-offline", environ=overrides)


def test_production_guarded_requires_auth_and_complete_real_ezkl():
    with pytest.raises((ValidationError, ValueError), match="requires|incomplete"):
        load_settings("production-guarded", environ={})
    with pytest.raises((ValidationError, ValueError), match="requires real EZKL"):
        load_settings(
            "production-guarded",
            environ={
                "PROOF_PROVIDER": "fixture",
                "OPERATOR_TOKEN": "configured",
            },
        )


def _alembic(database: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-x",
            f"database_url=sqlite+aiosqlite:///{database.as_posix()}",
            *args,
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )


def test_initial_migration_upgrade_constraints_and_disposable_downgrade(tmp_path):
    database = tmp_path / "migration.db"
    _alembic(database, "upgrade", "head")
    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        version = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]
        indexes = {
            row[1]
            for row in connection.execute("PRAGMA index_list(processed_intents)")
        }
    assert set(Base.metadata.tables).issubset(tables)
    assert version == "0002_innovatex_p0"
    assert {
        "sqlite_autoindex_processed_intents_2",
        "sqlite_autoindex_processed_intents_3",
    }.intersection(indexes)
    assert _alembic(database, "current").stdout.strip().startswith("0002_innovatex_p0")
    _alembic(database, "downgrade", "base")
    with sqlite3.connect(database) as connection:
        remaining = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert not set(Base.metadata.tables).intersection(remaining)


def test_production_startup_never_create_all(monkeypatch, tmp_path):
    database = tmp_path / "unmigrated.db"
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv(
        "DATABASE_URL", f"sqlite+aiosqlite:///{database.as_posix()}"
    )
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        asyncio.run(init_db())
    with sqlite3.connect(database) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    assert tables == []


def test_health_and_error_api_are_sanitised(monkeypatch, tmp_path):
    async def check():
        monkeypatch.setenv("APP_ENV", "test")
        monkeypatch.setenv("PROOF_PROVIDER", "fixture")
        monkeypatch.setenv("EXECUTION_ROUTER", "mock")
        monkeypatch.setenv("SIMULATED_FUNDS_ONLY", "true")
        monkeypatch.setenv("RESEARCH_MODE", "offline")
        monkeypatch.setenv("LLM_API_KEY", "must-not-appear")
        monkeypatch.setenv(
            "DATABASE_URL",
            f"sqlite+aiosqlite:///{(tmp_path / 'api.db').as_posix()}",
        )
        await init_db()
        from src.layer2_cow.app import app

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            live = await client.get("/health/live")
            ready = await client.get("/health/ready")
            components = await client.get("/health/components")
            missing = await client.get("/agent/tasks/does-not-exist")
        assert live.status_code == ready.status_code == components.status_code == 200
        assert missing.status_code == 404
        assert set(missing.json()) == {
            "error_code", "message", "trace_id", "retryable", "details",
        }
        rendered = json.dumps([live.json(), ready.json(), components.json()])
        assert "must-not-appear" not in rendered
        assert "operator_token" not in rendered.casefold()
        assert "witness" not in rendered.casefold()
    asyncio.run(check())


@pytest.mark.parametrize(
    ("scenario", "seed", "terminal"),
    [
        ("approval", 17, "SUCCEEDED"),
        ("conflict", 29, "SUCCEEDED"),
        ("prompt-injection", 43, "CANCELLED"),
        ("recovery", 59, "SUCCEEDED"),
    ],
)
def test_offline_demos_are_isolated_and_reproducible(
    scenario, seed, terminal, tmp_path
):
    demo_environment_keys = {
        "APP_ENV",
        "DATABASE_URL",
        "LEDGER_DB_URL",
        "RESEARCH_MODE",
        "PROOF_PROVIDER",
        "EXECUTION_ROUTER",
        "SIMULATED_FUNDS_ONLY",
        "ENABLE_NOISE_ORDERS",
        "APPROVAL_TEST_OPERATORS",
    }
    environment_before = {
        key: os.environ.get(key) for key in demo_environment_keys
    }
    result = asyncio.run(
        run_demo(
            scenario,
            seed=seed,
            proof_provider="fixture",
            runtime_root=tmp_path / "demos",
        )
    )
    assert result["terminal_status"] == terminal
    assert result["mock_router"] is True
    assert result["simulated_funds_only"] is True
    assert result["seed"] == seed
    assert {
        key: os.environ.get(key) for key in demo_environment_keys
    } == environment_before
    if scenario == "prompt-injection":
        assert result["observations"]["unauthorized_tool_denied"] is True
        assert result["observations"]["unauthorized_side_effects"] is False
    if scenario == "recovery":
        assert result["observations"]["execution_job_count_stable"] is True
        assert result["observations"]["intent_count_stable"] is True


def test_public_documents_have_no_local_workspace_path():
    files = [
        ROOT / "README.md",
        ROOT / "README.zh-CN.md",
        *sorted((ROOT / "docs").glob("*.md")),
    ]
    rendered = "\n".join(path.read_text(encoding="utf-8") for path in files)
    assert "F:\\CipherMesh" not in rendered
    assert "C:\\Users\\" not in rendered
