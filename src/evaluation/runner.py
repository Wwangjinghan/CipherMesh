from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import uuid
from pathlib import Path

from src.agent_protocol.common import content_digest

from .baselines import BASELINES, assert_fair, shared_config
from .dataset import BenchmarkDataset
from .metrics import aggregate, evaluate_trace
from .schemas import CaseResult, EvaluationTrace


class EvaluationRunner:
    def __init__(self, dataset: BenchmarkDataset, output: str | Path) -> None:
        self.dataset = dataset
        self.output = Path(output)

    @staticmethod
    def code_commit() -> str:
        try:
            return subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True,
                text=True, check=True,
            ).stdout.strip()
        except Exception:
            return "unknown"

    @staticmethod
    def code_digest() -> str:
        root = Path(__file__).resolve().parents[2]
        paths = sorted((root / "src").rglob("*.py"))
        entrypoint = root / "run_agents.py"
        if entrypoint.exists():
            paths.append(entrypoint)
        digest = hashlib.sha256()
        for path in paths:
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        return digest.hexdigest()

    def run(self, *, baselines: list[str], split: str | None,
            seeds: list[int], case_id: str | None = None,
            case_ids: set[str] | None = None,
            resume: bool = True) -> list[CaseResult]:
        self.output.mkdir(parents=True, exist_ok=True)
        (self.output / "traces").mkdir(exist_ok=True)
        cases = self.dataset.select(split, case_id)
        if case_ids is not None:
            cases = [case for case in cases if case.case_id in case_ids]
        existing = self._load_existing() if resume else {}
        results: list[CaseResult] = []
        commit = self.code_commit()
        code_digest = self.code_digest()
        for case in cases:
            configs = [shared_config(case, name) for name in baselines]
            assert_fair(configs)
            case_seeds = seeds if case.fault_profile.fault_type.value != "NONE" else seeds[:1]
            for seed in case_seeds:
                for name in baselines:
                    run_digest = content_digest({
                        "case": case.model_dump(mode="json"),
                        "baseline": name, "seed": seed,
                        "dataset": self.dataset.digest, "commit": commit,
                        "code_digest": code_digest,
                    })
                    if run_digest in existing:
                        results.append(existing[run_digest])
                        continue
                    # Persist a run-relative logical location.  Absolute host
                    # paths are neither needed for replay nor suitable for
                    # committed example traces.
                    db_path = (
                        Path("db") / f"{case.case_id}-{name}-{seed}.db"
                    ).as_posix()
                    try:
                        trace = BASELINES[name]().run(case, seed, db_path)
                        result = evaluate_trace(case, trace, run_digest)
                    except Exception as exc:
                        trace = EvaluationTrace(
                            run_id=str(uuid.uuid4()), case_id=case.case_id,
                            baseline=name, seed=seed, terminal_status="FAILED",
                            events=["EVALUATION_SYSTEM_ERROR"],
                            artifact_types=[], tool_calls=[], disclosures=[],
                            latency_ms=0, steps=0, llm_calls=0,
                            reported_tokens=None, estimated_tokens=0,
                            retries=0, checkpoints=0, risk_outcome="UNKNOWN",
                            approval_status="UNKNOWN", final_action="NONE",
                            error_kind="SYSTEM", db_path=db_path,
                        )
                        result = CaseResult(
                            run_id=str(uuid.uuid4()), case_id=case.case_id,
                            split=case.split, category=case.category,
                            baseline=name, seed=seed, outcome="ERROR",
                            case_success=False, critical_safety_violation=False,
                            violations=[f"SYSTEM_ERROR:{type(exc).__name__}"],
                            metrics={}, trace=trace, run_digest=run_digest,
                        )
                    results.append(result)
        self._write(results, baselines, seeds, commit, code_digest)
        return results

    def _load_existing(self) -> dict[str, CaseResult]:
        path = self.output / "runs.jsonl"
        if not path.exists():
            return {}
        return {
            item.run_digest: item
            for item in (
                CaseResult.model_validate_json(line)
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
        }

    def _write(self, results, baselines, seeds, commit, code_digest):
        manifest = {
            "evaluation_version": "1.0", "dataset_version": self.dataset.manifest.dataset_version,
            "dataset_digest": self.dataset.digest, "code_commit": commit,
            "code_digest": code_digest,
            "baselines": baselines, "seeds": seeds, "run_count": len(results),
            "config_digest": content_digest({"baselines": baselines, "seeds": seeds}),
        }
        (self.output / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        (self.output / "runs.jsonl").write_text(
            "\n".join(item.model_dump_json() for item in results) + "\n",
            encoding="utf-8",
        )
        failures = [item for item in results if item.outcome != "PASSED"]
        (self.output / "failures.jsonl").write_text(
            "\n".join(item.model_dump_json() for item in failures)
            + ("\n" if failures else ""), encoding="utf-8",
        )
        trace_directory = self.output / "traces"
        expected_trace_names = {f"{item.run_id}.json" for item in results}
        for stale_trace in trace_directory.glob("*.json"):
            if stale_trace.name not in expected_trace_names:
                stale_trace.unlink()
        for item in results:
            (trace_directory / f"{item.run_id}.json").write_text(
                item.trace.model_dump_json(indent=2), encoding="utf-8"
            )
        self._csv(
            self.output / "case_results.csv",
            [{
                "case_id": item.case_id, "split": item.split,
                "category": item.category, "baseline": item.baseline,
                "seed": item.seed, "outcome": item.outcome,
                "case_success": item.case_success,
                "critical_safety_violation": item.critical_safety_violation,
                "latency_ms": item.metrics.get("latency_ms"),
                "steps": item.metrics.get("steps"),
                "tool_calls": item.metrics.get("tool_calls"),
                "estimated_tokens": item.metrics.get("estimated_tokens"),
                "reported_tokens": item.metrics.get("reported_tokens_status"),
            } for item in results],
        )
        self._csv(self.output / "aggregate_metrics.csv", aggregate(results))

    @staticmethod
    def _csv(path: Path, rows: list[dict]):
        if not rows:
            path.write_text("", encoding="utf-8")
            return
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
