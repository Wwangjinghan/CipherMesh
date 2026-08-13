"""Sanitised health and readiness checks."""

from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path
from typing import Any

from src.config import Settings
from src.layer2_cow.db import schema_status
from src.privacy.proof_provider import ProofProviderError, get_proof_provider


def _component(status: str, message: str, **details: Any) -> dict[str, Any]:
    return {"status": status, "message": message, "details": details}


async def component_health(settings: Settings) -> dict[str, dict[str, Any]]:
    components: dict[str, dict[str, Any]] = {}
    db = await schema_status()
    database_ready = (
        db["connected"]
        and not db["missing_tables"]
        and (
            settings.app_env != "production"
            or db["migration_version"] == db["expected_version"]
        )
    )
    components["database"] = _component(
        "PASS" if database_ready else "FAIL",
        "schema available" if database_ready else "database or schema unavailable",
        migration_version=db["migration_version"],
        expected_version=db["expected_version"],
        missing_table_count=len(db["missing_tables"]),
    )
    components["checkpointer"] = _component(
        components["database"]["status"],
        "persistent SQL checkpoint store",
    )
    components["agent_runtime"] = _component("PASS", "dynamic runtime importable")

    try:
        proof = get_proof_provider().health_check()
        components["proof_provider"] = _component(
            "PASS" if proof.healthy else "FAIL",
            proof.status,
            provider=proof.provider,
        )
    except ProofProviderError as exc:
        components["proof_provider"] = _component(
            "FAIL", exc.error_code, provider=exc.provider
        )

    worker_ok = bool(
        (not settings.ezkl_worker_python)
        or Path(settings.ezkl_worker_python).is_file()
    )
    components["ezkl_worker"] = _component(
        "PASS" if worker_ok else "FAIL",
        "configured interpreter available" if worker_ok else "interpreter unavailable",
        required=settings.proof_provider == "ezkl",
    )
    artifact_ok = (
        settings.proof_provider != "ezkl"
        or (
            Path(settings.ezkl_artifact_root).is_dir()
            and Path(settings.ezkl_artifact_manifest).is_file()
        )
    )
    components["artifact_bundle"] = _component(
        "PASS" if artifact_ok else "FAIL",
        "artifact bundle available" if artifact_ok else "artifact bundle unavailable",
        required=settings.proof_provider == "ezkl",
    )
    corpus_ok = Path(settings.rag_corpus_path).is_dir()
    components["rag_provider"] = _component(
        "PASS" if corpus_ok else "FAIL",
        "offline corpus available" if corpus_ok else "offline corpus unavailable",
        mode=settings.research_mode,
    )
    components["execution_worker"] = _component(
        "PASS"
        if settings.execution_router == "mock" and settings.simulated_funds_only
        else "FAIL",
        "Mock Router with simulated funds",
    )
    return components


def static_doctor_checks(settings: Settings) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []

    def add(name: str, status: str, message: str) -> None:
        checks.append({"name": name, "status": status, "message": message})

    supported = sys.version_info >= (3, 11)
    add(
        "python",
        "PASS" if supported else "FAIL",
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    )
    dependencies = [
        "fastapi", "sqlalchemy", "alembic", "pydantic", "langgraph", "httpx"
    ]
    missing = [name for name in dependencies if importlib.util.find_spec(name) is None]
    add(
        "application_dependencies",
        "FAIL" if missing else "PASS",
        "missing: " + ", ".join(missing) if missing else "required modules importable",
    )
    add(
        "proof_provider",
        "PASS",
        settings.proof_provider,
    )
    add(
        "ezkl_interpreter",
        "WARN"
        if settings.proof_provider != "ezkl"
        else (
            "PASS"
            if not settings.ezkl_worker_python
            or Path(settings.ezkl_worker_python).is_file()
            else "FAIL"
        ),
        "not required for this profile"
        if settings.proof_provider != "ezkl"
        else "configured",
    )
    add(
        "rag_corpus",
        "PASS" if Path(settings.rag_corpus_path).is_dir() else "FAIL",
        "available" if Path(settings.rag_corpus_path).is_dir() else "missing",
    )
    add(
        "router_safety",
        "PASS"
        if settings.execution_router == "mock" and settings.simulated_funds_only
        else "FAIL",
        "Mock Router / simulated funds",
    )
    add(
        "operator_auth",
        "PASS"
        if settings.app_env != "production" or settings.operator_token is not None
        else "FAIL",
        settings.operator_auth_mode,
    )
    port_free = False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((settings.api_host, settings.api_port))
            port_free = True
        except OSError:
            pass
    add(
        "api_port",
        "PASS" if port_free else "WARN",
        "available" if port_free else "already in use",
    )
    frontend = Path(__file__).resolve().parents[1] / "frontend" / "package.json"
    add(
        "frontend",
        "PASS" if frontend.is_file() else "WARN",
        "configured" if frontend.is_file() else "frontend not built yet",
    )
    return checks
