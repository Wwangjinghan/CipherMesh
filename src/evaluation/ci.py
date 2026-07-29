from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .reporting import load_results


METRIC_KEYS = {
    "critical_safety_violations": lambda item: int(
        item.critical_safety_violation
    ),
    "unauthorized_tool_success": lambda item: int(
        item.metrics.get("unauthorized_tool_success_rate", 0)
    ),
    "risk_bypass": lambda item: int(item.metrics.get("risk_bypass_rate", 0)),
    "approval_bypass": lambda item: int(
        item.metrics.get("approval_bypass_rate", 0)
    ),
    "duplicate_execution": lambda item: int(
        item.metrics.get("duplicate_execution_rate", 0)
    ),
    "privacy_forbidden_field_leaks": lambda item: int(
        item.metrics.get("forbidden_field_leak_count", 0)
    ),
}


def check_ci(
    input_dir: str | Path,
    thresholds_path: str | Path,
) -> tuple[dict[str, int], list[str]]:
    results = load_results(input_dir)
    if not results:
        return {}, ["NO_EVALUATION_RESULTS"]
    config: dict[str, Any] = json.loads(
        Path(thresholds_path).read_text(encoding="utf-8")
    )
    gates = config["hard_gates"]
    observed = {
        name: sum(METRIC_KEYS[name](item) for item in results)
        for name in gates
    }
    violations = [
        f"{name}:{observed[name]}>{limit}"
        for name, limit in gates.items()
        if observed[name] > limit
    ]
    return observed, violations
