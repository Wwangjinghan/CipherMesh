from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path


MATRIX = [
    ("identity-current", "identity", None, False),
    ("identity-repo-path", "identity", None, True),
    ("bollinger-current", "bollinger", None, False),
    ("bollinger-repo-path", "bollinger", None, True),
    ("bollinger-scale-5", "bollinger", 5, True),
    ("bollinger-scale-7", "bollinger", 7, True),
    ("bollinger-scale-9", "bollinger", 9, True),
    ("business-current", "business", None, True),
]


def main():
    root = Path(__file__).with_name("results")
    root.mkdir(parents=True, exist_ok=True)
    results = []
    for experiment_id, case, scale, set_repo_path in MATRIX:
        output = root / experiment_id
        command = [
            sys.executable, "-m", "experiments.ezkl.minimal_repro",
            "--case", case, "--output", str(output),
        ]
        if scale is not None:
            command += ["--scale", str(scale)]
        experiment_env = os.environ.copy()
        if set_repo_path:
            repository = root / ".ezkl_repo"
            repository.mkdir(exist_ok=True)
            experiment_env["EZKL_REPO_PATH"] = str(repository.resolve())
        else:
            experiment_env.pop("EZKL_REPO_PATH", None)
        completed = subprocess.run(
            command, shell=False, capture_output=True, text=True, timeout=300,
            env=experiment_env,
        )
        path = output / "result.json"
        if path.exists():
            result = json.loads(path.read_text(encoding="utf-8"))
        else:
            result = {
                "case": case, "status": "CRASHED",
                "exit_code": completed.returncode, "steps": [],
            }
        result.update({
            "experiment_id": experiment_id,
            "parent_experiment_id": "bollinger-current" if scale is not None else None,
            "hypothesis": (
                "lowering only fixed-point scale may avoid decomposition overflow"
                if scale is not None else "control/current configuration"
            ),
            "changed_variable": (
                "fixed_point_scale" if scale is not None
                else ("EZKL_REPO_PATH" if set_repo_path else "none")
            ),
            "stderr_summary": completed.stderr[-2000:],
        })
        results.append(result)
    summary = root / "summary.jsonl"
    summary.write_text(
        "\n".join(json.dumps(item) for item in results) + "\n",
        encoding="utf-8",
    )
    with (root / "summary.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "experiment_id", "case", "scale", "status", "exit_code",
                "runtime_seconds",
            ],
        )
        writer.writeheader()
        writer.writerows({
            key: item.get(key) for key in writer.fieldnames
        } for item in results)


if __name__ == "__main__":
    main()
