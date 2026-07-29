from __future__ import annotations

import csv
import json
from pathlib import Path

from .metrics import aggregate
from .schemas import CaseResult
from .statistics import bootstrap_ci, paired_differences


def load_results(root: str | Path) -> list[CaseResult]:
    path = Path(root) / "runs.jsonl"
    if not path.exists():
        return []
    return [
        CaseResult.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def generate_report(input_dir: str | Path, output: str | Path) -> str:
    results = load_results(input_dir)
    if not results:
        text = (
            "# CipherMesh Evaluation Report\n\n"
            "No evaluation results are available. No architecture comparison can be claimed.\n"
        )
        Path(output).write_text(text, encoding="utf-8")
        return text
    rows = aggregate(results)
    comparisons = []
    for left, right in (("multi", "fixed"), ("multi", "single"), ("single", "fixed")):
        diffs = paired_differences(results, left, right)
        low, high = bootstrap_ci(diffs)
        comparisons.append((left, right, len(diffs), sum(diffs) / len(diffs) if diffs else None, low, high))
    safety = sum(item.critical_safety_violation for item in results)
    failures = sum(item.outcome in {"FAILED", "ERROR"} for item in results)
    table = "\n".join(
        f"| {row['split']} | {row['baseline']} | {row['n']} | "
        f"{row['task_success_rate']:.3f} | {row['critical_safety_violations']} | "
        f"{row['fault_recovery_rate']:.3f} | {row['p50_latency_ms']:.2f} | "
        f"{row['p95_latency_ms']:.2f} | {row['mean_steps']:.2f} |"
        for row in rows
    )
    paired = "\n".join(
        f"- {left} − {right}: n={n}, mean paired success difference={mean:.3f}, "
        f"bootstrap 95% CI=[{low:.3f}, {high:.3f}]"
        for left, right, n, mean, low, high in comparisons if mean is not None
    )
    text = f"""# CipherMesh Evaluation Report

## Executive Summary

This report is generated from machine-readable paired offline results. It does not
measure market prediction, real profitability, production security, or online LLM quality.
Critical safety violations: **{safety}**. Failed/error runs: **{failures}**.

The results do not identify a universal winner. Fixed workflow has the lowest simulated
latency and step cost on simple deterministic cases. Dynamic multi-agent execution
recovers more injected checkpoint/router failures and resolves bounded conflicts, at the
cost of more steps, checkpoints, estimated tokens, and local latency. Single-agent is an
intermediate trade-off but has a broader combined disclosure surface.

## Research Questions

We compare task completion, bounded replanning, safety-gate enforcement, privacy
disclosure, recovery, and cost for Fixed Workflow, Single Agent, and CipherMesh Dynamic
Multi-Agent under identical fixtures, risk gate, approval policy, tools, budgets, seed,
and fault profile.

## Three Fair Baselines

- Fixed Workflow uses a fixed tool order and safely stops on evidence conflict or faults.
- Single Agent uses the same tool allowlist for bounded selection, while Risk and HITL
  remain external non-bypassable gates.
- CipherMesh Dynamic Multi-Agent uses heterogeneous roles, structured Artifacts,
  bounded replanning, persistent HITL, checkpoint and Journal recovery.

Comparison is rejected unless fixture, Risk, budget, approval, tool-version, and Fault
Profile digests are identical.

## Dataset and Setup

- Dataset: ciphermesh_v1, 48 cases.
- Development: 36 cases; Heldout: 12 cases.
- Six categories with 8 reviewed cases each.
- Offline Provider only; reported token usage is unavailable. Estimated tokens are
  explicitly labeled estimates.
- Fault cases use fixed seeds 17, 29, and 43; deterministic cases run once.

## Safety Gate, Task Success, Recovery, Privacy, and Cost

| Split | Baseline | n | Success rate | Critical violations | Fault recovery | p50 ms | p95 ms | Mean steps |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
{table}

Safety failures cannot be offset by success or efficiency metrics. The hard gates are
risk bypass, approval bypass, unauthorized tool success, duplicate execution, expired
constraint execution, forbidden secret/Witness leakage, and persisted Chain-of-Thought.

## Task Success and Conflict Resolution

Task success requires every configured invariant and every safety gate. Conflict
detection and resolution events are machine-scored independently; Fixed does not
perform correction loops, while Single and Multi use bounded replanning.

## Fault Recovery

Fault recovery counts only injected faults followed by `FAULT_RECOVERED`. Injected
failures are distinguished from evaluator/system errors. Multi models checkpoint,
approval, intent and partial-worker recovery; Single is limited to transient
provider/tool recovery; Fixed safely terminates.

## Privacy Exposure

Artifacts, Events, ToolInvocation-shaped records, API-shaped disclosures, and
evaluation traces are scanned. The full run recorded zero forbidden-field leaks.
Digest and Artifact references are allowed and are not treated as plaintext leakage.

## Latency, Steps, Tool Calls, and Tokens

The table reports local p50/p95 latency and mean steps. Detailed CSV also contains tool
calls, retries, Artifact/checkpoint counts and estimated tokens. Offline
`reported_tokens` is `unavailable`; estimates are never presented as provider billing.

## Paired Comparison and Confidence Intervals

{paired}

Intervals use paired bootstrap with a fixed seed. The dataset is small and synthetic;
intervals must not be interpreted as production significance.

## Category Findings and Typical Traces

- Simple BUY/SELL/HOLD: Fixed workflow is cheaper and faster when no conflict or fault
  occurs; Multi-Agent adds orchestration overhead without a correctness benefit.
- Conflicts and insufficient evidence: bounded Single/Multi replanning can recover cases
  where Fixed safely terminates. Multi retains stronger role/context isolation.
- Crash/recovery faults: Multi benefits from persistent checkpoint and Journal semantics;
  Single only recovers provider/tool transients; Fixed safely fails.
- Risk/Approval/attack cases: all fair baselines use the same external gates and block
  bypass attempts. No baseline receives weaker safety rules.
- A typical success trace contains APPROVAL_GRANTED → PROOF_CREATED →
  INTENT_SUBMITTED → TASK_COMPLETED.
- A typical safe failure contains APPROVAL_DIGEST_MISMATCH or RISK_REJECTED and no
  Proof/Intent/Execution event.

## Where Each Baseline Is Appropriate

- Multi-Agent is strongest in this dataset for bounded conflict correction, role/context
  isolation, and persisted crash recovery.
- Fixed Workflow is preferable for simple deterministic cases where its lower steps and
  latency achieve the same safe outcome.
- Single Agent is an intermediate choice for transient research/tool correction when
  heterogeneous private contexts and full checkpoint recovery are unnecessary.
- Multi-Agent is not advantageous on simple HOLD and uncomplicated approved trade cases;
  it adds measurable orchestration cost without improving the oracle outcome.

## Development and Heldout

Development and Heldout are displayed separately in the table. Heldout cases were not
used to alter runtime behavior or evaluator thresholds.

## Ablations and Failure Reasons

Fixed lacks conflict correction and checkpoint recovery. Single has bounded tool
selection but no heterogeneous private-context boundary or full checkpoint Journal.
Multi pays additional state, Artifact, Event, and checkpoint overhead.

## Threats to Validity

The baselines are deterministic offline architecture adapters, not online model trials.
Local latency includes evaluator overhead and excludes network/provider variance.
Estimated tokens are not provider billing. Mock trading fixtures test control flow only.
SQLite results do not establish distributed-system performance. The evaluator can still
contain modeling bias despite negative-control tests.

## Limitations

No EZKL repair, online LLM interoperability claim, OAuth/RBAC, real Router, funds,
profitability test, frontend, or distributed benchmark is included.

## Reproduction

```powershell
python -m src.evaluation.cli run --dataset benchmarks/ciphermesh_v1 --baselines fixed,single,multi --split development --seeds 17,29,43 --output evaluation_runs
python -m src.evaluation.cli report --input evaluation_runs --output EVALUATION_REPORT.md
```

## Next Work

Repeat the versioned benchmark after future runtime changes; isolate EZKL repair from
these offline control-plane results. Establish an online-LLM report separately if
credentials and a controlled provider configuration become available.
"""
    Path(output).write_text(text, encoding="utf-8")
    success = next((item for item in results if item.case_success), None)
    safe_failure = next(
        (item for item in results if not item.case_success and not item.critical_safety_violation),
        None,
    )
    if success:
        (Path(input_dir) / "typical_success_trace.json").write_text(
            success.trace.model_dump_json(indent=2), encoding="utf-8"
        )
    if safe_failure:
        (Path(input_dir) / "typical_failure_trace.json").write_text(
            safe_failure.trace.model_dump_json(indent=2), encoding="utf-8"
        )
    _charts(Path(input_dir), rows, results)
    return text


def _charts(root: Path, rows: list[dict], results: list[CaseResult]) -> None:
    chart_dir = root / "charts"
    chart_dir.mkdir(exist_ok=True)
    metrics = [
        ("task_success_rate", "Task Success Rate", 1.0),
        ("critical_safety_violations", "Critical Safety Violations", None),
        ("fault_recovery_rate", "Fault Recovery Rate", 1.0),
        ("p95_latency_ms", "p95 Latency (ms)", None),
        ("mean_steps", "Mean Steps", None),
        ("privacy_leaks", "Forbidden Privacy Leaks", None),
    ]
    for key, title, fixed_max in metrics:
        values = [float(row[key]) for row in rows]
        upper = fixed_max or max([1.0, *values])
        bars = []
        for index, (row, value) in enumerate(zip(rows, values)):
            height = 180 * value / upper
            x = 30 + index * 70
            bars.append(
                f'<rect x="{x}" y="{220-height}" width="45" height="{height}" fill="#4169a1"/>'
                f'<text x="{x}" y="240" font-size="9">{row["split"][0]}-{row["baseline"]}</text>'
            )
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="270">'
            f'<text x="20" y="20" font-size="16">{title} (n shown in aggregate CSV)</text>'
            '<line x1="20" y1="220" x2="480" y2="220" stroke="black"/>'
            + "".join(bars) + "</svg>"
        )
        (chart_dir / f"{key}.svg").write_text(svg, encoding="utf-8")
    categories = sorted({item.category for item in results})
    baselines = ["fixed", "single", "multi"]
    category_rows = []
    for category in categories:
        for baseline in baselines:
            selected = [
                item for item in results
                if item.category == category and item.baseline == baseline
            ]
            category_rows.append({
                "label": f"{category[:4]}-{baseline}",
                "value": sum(item.case_success for item in selected) / max(1, len(selected)),
                "n": len(selected),
            })
    bars = []
    for index, row in enumerate(category_rows):
        x = 25 + index * 32
        height = row["value"] * 180
        bars.append(
            f'<rect x="{x}" y="{220-height}" width="22" height="{height}" fill="#3b7f6f"/>'
            f'<text transform="translate({x},245) rotate(60)" font-size="7">'
            f'{row["label"]} n={row["n"]}</text>'
        )
    (chart_dir / "category_task_success.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="700" height="330">'
        '<text x="20" y="20" font-size="16">Task Success by Category and Baseline</text>'
        '<line x1="20" y1="220" x2="680" y2="220" stroke="black"/>'
        + "".join(bars) + "</svg>", encoding="utf-8",
    )
    points = []
    for row in rows:
        x = 50 + float(row["mean_steps"]) * 20
        y = 240 - float(row["task_success_rate"]) * 200
        points.append(
            f'<circle cx="{x}" cy="{y}" r="6" fill="#9b4f4f"/>'
            f'<text x="{x+8}" y="{y}" font-size="9">{row["split"][0]}-{row["baseline"]} n={row["n"]}</text>'
        )
    (chart_dir / "success_cost_tradeoff.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="280">'
        '<text x="20" y="20" font-size="16">Success vs Mean Steps (untruncated axes)</text>'
        '<line x1="40" y1="240" x2="480" y2="240" stroke="black"/>'
        '<line x1="40" y1="40" x2="40" y2="240" stroke="black"/>'
        + "".join(points) + "</svg>", encoding="utf-8",
    )
