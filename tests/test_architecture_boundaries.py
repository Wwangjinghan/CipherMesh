from __future__ import annotations

import ast
from pathlib import Path

from fastapi.routing import APIRoute


ROOT = Path(__file__).resolve().parents[1]


def test_production_source_does_not_depend_on_deprecated_layer1():
    violations: list[str] = []
    for path in (ROOT / "src").rglob("*.py"):
        if "layer1_perception" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            if any(name.startswith("src.layer1_perception") for name in names):
                violations.append(str(path.relative_to(ROOT)))
    assert violations == []


def test_compatibility_entry_is_composition_root_and_preserves_routes():
    from src.layer2_cow.app import app, submit_intent
    from src.layer2_cow.gateway import submit_intent as gateway_submit_intent

    paths = {route.path for route in app.routes if isinstance(route, APIRoute)}
    assert submit_intent is gateway_submit_intent
    assert {
        "/submit_intent",
        "/health/live",
        "/agent/tasks",
        "/api/coordination/demo",
        "/api/strategic/arena",
    } <= paths
    source = (ROOT / "src" / "layer2_cow" / "app.py").read_text(encoding="utf-8")
    assert "@app." not in source
    assert "create_app()" in source


def test_strategic_arena_declares_non_authoritative_sandbox_boundary():
    from src.strategic_coordination.arena import (
        StrategicArenaRequest,
        build_strategic_arena,
    )

    result = build_strategic_arena(StrategicArenaRequest())
    assert result.execution_scope == "DETERMINISTIC_SANDBOX"
    assert result.settlement_effect == "NONE"
    assert result.authoritative_for_funds is False


def test_ether_lattice_source_has_no_production_api_dependency():
    experiment = ROOT / "frontend" / "src" / "ether-lattice" / "EtherLatticeDashboard.tsx"
    source = experiment.read_text(encoding="utf-8")
    assert 'from "../api"' not in source
    assert "fetch(" not in source
    assert "WebSocket" not in source
