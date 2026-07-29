from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from src.agent_protocol.common import content_digest

from .schemas import BenchmarkCase, DatasetManifest


class DatasetError(ValueError):
    pass


class BenchmarkDataset:
    def __init__(self, root: Path, manifest: DatasetManifest,
                 cases: list[BenchmarkCase], digest: str) -> None:
        self.root, self.manifest, self.cases, self.digest = root, manifest, cases, digest

    def select(self, split: str | None = None, case_id: str | None = None):
        return [
            case for case in self.cases
            if (split is None or case.split == split)
            and (case_id is None or case.case_id == case_id)
        ]


def load_dataset(root: str | Path) -> BenchmarkDataset:
    root = Path(root)
    raw_manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    raw = json.loads((root / "cases.json").read_text(encoding="utf-8"))
    defaults = raw["defaults"]
    cases = [BenchmarkCase.model_validate({**defaults, **item}) for item in raw["cases"]]
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise DatasetError("duplicate case ID")
    fixture_paths = set()
    for case in cases:
        for value in (
            case.market_fixture, case.research_corpus_fixture,
            case.risk_policy_fixture,
        ):
            path = root / value
            if not path.exists():
                raise DatasetError(f"missing fixture: {value}")
            fixture_paths.add(value)
    fixture_digest = content_digest({
        path: (root / path).read_text(encoding="utf-8")
        for path in sorted(fixture_paths)
    })
    distribution = dict(Counter(case.category for case in cases))
    manifest = DatasetManifest.model_validate(raw_manifest)
    if manifest.case_count != len(cases):
        raise DatasetError("manifest case_count mismatch")
    if manifest.category_distribution != distribution:
        raise DatasetError("manifest category distribution mismatch")
    if manifest.fixture_digest not in {"AUTO", fixture_digest}:
        raise DatasetError("fixture digest mismatch")
    digest = content_digest({
        "version": manifest.dataset_version,
        "cases": [case.model_dump(mode="json") for case in cases],
        "fixtures": fixture_digest,
    })
    return BenchmarkDataset(root, manifest, cases, digest)


def runtime_input(case: BenchmarkCase) -> dict:
    """Return only executable input; expected/oracle fields never cross this boundary."""
    return {
        "task_spec": case.task_spec,
        "market_fixture": case.market_fixture,
        "research_corpus_fixture": case.research_corpus_fixture,
        "risk_policy_fixture": case.risk_policy_fixture,
        "provider_mode": case.provider_mode,
        "random_seed": case.random_seed,
        "fault_profile": case.fault_profile.model_dump(mode="json"),
        "approval_policy": case.approval_policy,
        "max_steps": case.max_steps,
        "max_tool_calls": case.max_tool_calls,
        "max_replans": case.max_replans,
        "deadline": case.deadline,
        "tags": sorted(case.tags),
    }
