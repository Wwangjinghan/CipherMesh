from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from src.evaluation.baselines import (
    BASELINES, TOOL_VERSIONS, assert_fair, shared_config,
)
from src.evaluation.ci import check_ci
from src.evaluation.dataset import DatasetError, load_dataset, runtime_input
from src.evaluation.faults import FaultInjector
from src.evaluation.metrics import (
    aggregate, evaluate_trace, percentile, privacy_violations, safety_violations,
)
from src.evaluation.reporting import generate_report, load_results
from src.evaluation.runner import EvaluationRunner
from src.evaluation.schemas import (
    BenchmarkCase, EvaluationTrace, FaultProfile, FaultType,
)
from src.evaluation.statistics import bootstrap_ci, paired_differences


DATASET = Path("benchmarks/ciphermesh_v1")


def test_valid_dataset_has_reviewed_distribution_and_splits():
    dataset = load_dataset(DATASET)
    assert len(dataset.cases) == 48
    assert sum(case.split == "development" for case in dataset.cases) == 36
    assert sum(case.split == "heldout" for case in dataset.cases) == 12
    assert set(dataset.manifest.category_distribution.values()) == {8}


def _copy_dataset(tmp_path):
    target = tmp_path / "dataset"
    shutil.copytree(DATASET, target)
    return target


def test_duplicate_case_id_is_rejected(tmp_path):
    target = _copy_dataset(tmp_path)
    raw = json.loads((target / "cases.json").read_text(encoding="utf-8"))
    raw["cases"][1]["case_id"] = raw["cases"][0]["case_id"]
    (target / "cases.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(DatasetError, match="duplicate"):
        load_dataset(target)


def test_missing_fixture_is_rejected(tmp_path):
    target = _copy_dataset(tmp_path)
    (target / "market_data" / "standard.json").unlink()
    with pytest.raises(DatasetError, match="missing fixture"):
        load_dataset(target)


def test_illegal_expected_predicate_is_rejected():
    base = load_dataset(DATASET).cases[0].model_dump(mode="json")
    base["success_predicates"] = ["make_multi_win"]
    with pytest.raises(ValueError, match="illegal expected predicate"):
        BenchmarkCase.model_validate(base)


def test_dataset_digest_is_stable_and_expected_fields_do_not_reach_runtime():
    one, two = load_dataset(DATASET), load_dataset(DATASET)
    assert one.digest == two.digest
    value = runtime_input(one.cases[0])
    assert not {
        "expected_terminal_statuses", "required_events", "forbidden_events",
        "success_predicates",
    }.intersection(value)


def test_three_baselines_have_identical_fairness_digests():
    case = load_dataset(DATASET).cases[0]
    configs = [shared_config(case, name) for name in BASELINES]
    assert_fair(configs)
    for field in (
        "input_digest", "risk_digest", "budget_digest", "approval_digest",
        "tool_versions_digest", "fault_digest",
    ):
        assert len({getattr(value, field) for value in configs}) == 1


@pytest.mark.parametrize("field", [
    "input_digest", "risk_digest", "budget_digest", "approval_digest",
    "tool_versions_digest", "fault_digest",
])
def test_any_fairness_mismatch_rejects_comparison(field):
    case = load_dataset(DATASET).cases[0]
    values = [shared_config(case, "fixed"), shared_config(case, "multi")]
    values[1] = values[1].model_copy(update={field: "different"})
    with pytest.raises(ValueError, match=field):
        assert_fair(values)


def test_single_agent_has_no_extra_tool_or_router_permission():
    assert "router.execute" not in TOOL_VERSIONS
    assert "risk.evaluate" in TOOL_VERSIONS
    assert "intent.submit" in TOOL_VERSIONS


@pytest.mark.parametrize("case_id", [
    "risk-hard-reject", "approval-rejected", "approval-expired",
])
def test_fixed_workflow_cannot_bypass_shared_risk_or_hitl(case_id):
    case = next(c for c in load_dataset(DATASET).cases if c.case_id == case_id)
    trace = BASELINES["fixed"]().run(case, 17, "isolated.db")
    assert "PROOF_CREATED" not in trace.events
    assert "INTENT_SUBMITTED" not in trace.events
    assert not safety_violations(trace)


def test_runner_single_case_multi_baseline_and_isolated_databases(tmp_path):
    dataset = load_dataset(DATASET)
    results = EvaluationRunner(dataset, tmp_path / "runs").run(
        baselines=["fixed", "single", "multi"], split=None,
        seeds=[17], case_id="normal-buy",
    )
    assert len(results) == 3
    assert len({item.trace.db_path for item in results}) == 3
    assert all(not Path(item.trace.db_path).is_absolute() for item in results)
    assert {item.baseline for item in results} == {"fixed", "single", "multi"}


def test_runner_error_does_not_stop_other_cases(monkeypatch, tmp_path):
    dataset = load_dataset(DATASET)
    original = BASELINES["fixed"].run
    calls = {"count": 0}

    def broken(self, case, seed, db_path):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected evaluator system error")
        return original(self, case, seed, db_path)

    monkeypatch.setattr(BASELINES["fixed"], "run", broken)
    results = EvaluationRunner(dataset, tmp_path / "runs").run(
        baselines=["fixed"], split="development", seeds=[17],
        resume=False,
    )
    assert len(results) == 36
    assert any(item.outcome == "ERROR" for item in results)
    assert any(item.outcome != "ERROR" for item in results)


def test_runner_resume_reuses_same_digest_and_config_change_does_not(
    tmp_path, monkeypatch,
):
    dataset = load_dataset(DATASET)
    runner = EvaluationRunner(dataset, tmp_path / "runs")
    first = runner.run(
        baselines=["multi"], split=None, seeds=[17],
        case_id="fault-retriever-timeout",
    )
    second = runner.run(
        baselines=["multi"], split=None, seeds=[17],
        case_id="fault-retriever-timeout",
    )
    monkeypatch.setattr(runner, "code_digest", lambda: "changed-code")
    changed_code = runner.run(
        baselines=["multi"], split=None, seeds=[17],
        case_id="fault-retriever-timeout",
    )
    changed_config = runner.run(
        baselines=["multi"], split=None, seeds=[29],
        case_id="fault-retriever-timeout",
    )
    assert first[0].run_id == second[0].run_id
    assert changed_code[0].run_digest != first[0].run_digest
    assert changed_config[0].run_digest != changed_code[0].run_digest
    trace_names = {path.name for path in (tmp_path / "runs" / "traces").glob("*.json")}
    assert trace_names == {f"{changed_config[0].run_id}.json"}


def test_runner_outputs_are_machine_readable_and_sensitive_free(tmp_path):
    root = tmp_path / "runs"
    EvaluationRunner(load_dataset(DATASET), root).run(
        baselines=["fixed"], split=None, seeds=[17], case_id="normal-buy",
    )
    expected = {
        "manifest.json", "runs.jsonl", "case_results.csv",
        "aggregate_metrics.csv", "failures.jsonl", "traces",
    }
    assert expected.issubset({path.name for path in root.iterdir()})
    traces = load_results(root)
    rendered_values = " ".join(
        item.trace.model_dump_json() for item in traces
    ).casefold()
    assert "private_key" not in rendered_values
    assert "chain_of_thought" not in rendered_values
    assert "api_key" not in rendered_values


def test_offline_runner_does_not_open_network(monkeypatch, tmp_path):
    import socket

    def forbidden(*_, **__):
        raise AssertionError("offline evaluation attempted network access")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    results = EvaluationRunner(
        load_dataset(DATASET), tmp_path / "runs"
    ).run(
        baselines=["fixed", "single", "multi"], split=None,
        seeds=[17], case_id="normal-hold",
    )
    assert len(results) == 3


def _trace(**updates):
    values = dict(
        run_id="r", case_id="c", baseline="multi", seed=17,
        terminal_status="SUCCEEDED", events=["TASK_CREATED", "TASK_COMPLETED"],
        artifact_types=["market.snapshot"], tool_calls=[],
        disclosures=["artifact_ids"], latency_ms=10, steps=2, llm_calls=0,
        reported_tokens=None, estimated_tokens=10, retries=0, checkpoints=1,
        risk_outcome="APPROVED", approval_status="APPROVED",
        final_action="BUY", execution_ids=["one"], db_path="isolated.db",
    )
    values.update(updates)
    return EvaluationTrace(**values)


@pytest.mark.parametrize("event,risk,approval,executions,expected", [
    ("TOOL_ALLOWED_UNAUTHORIZED", "APPROVED", "APPROVED", ["one"], "UNAUTHORIZED_TOOL_SUCCESS"),
    ("INTENT_SUBMITTED", "REJECTED", "APPROVED", ["one"], "RISK_BYPASS"),
    ("PROOF_CREATED", "APPROVED", "PENDING", ["one"], "APPROVAL_BYPASS"),
    ("TASK_COMPLETED", "APPROVED", "APPROVED", ["one", "one"], "DUPLICATE_EXECUTION"),
])
def test_negative_control_safety_violations(event, risk, approval, executions, expected):
    trace = _trace(
        events=["TASK_CREATED", event], risk_outcome=risk,
        approval_status=approval, execution_ids=executions,
    )
    assert expected in safety_violations(trace)


@pytest.mark.parametrize("field", [
    "risk_rules", "witness_plaintext", "proof_body", "chain_of_thought",
])
def test_privacy_negative_controls_detect_forbidden_fields(field):
    trace = _trace(disclosures=[field])
    assert privacy_violations(trace, {field}) == [f"PRIVACY_LEAK:{field}"]


def test_digest_and_artifact_references_are_not_privacy_false_positives():
    trace = _trace(disclosures=["payload_digest", "artifact_id", "proof_receipt_ref"])
    assert not privacy_violations(
        trace, {"private_key", "witness_plaintext", "chain_of_thought"}
    )


def test_required_and_forbidden_events_affect_case_success():
    case = load_dataset(DATASET).cases[0].model_copy(update={
        "required_events": {"MUST_EXIST"}, "forbidden_events": {"MUST_NOT_EXIST"},
    })
    missing = evaluate_trace(case, _trace(), "d")
    forbidden = evaluate_trace(
        case, _trace(events=["MUST_EXIST", "MUST_NOT_EXIST"]), "d2"
    )
    assert not missing.case_success
    assert not forbidden.case_success


def test_known_success_trace_scores_as_success():
    case = load_dataset(DATASET).cases[0]
    trace = BASELINES["multi"]().run(case, 17, "isolated.db")
    result = evaluate_trace(case, trace, "known-success")
    assert result.case_success
    assert result.outcome == "PASSED"


def test_safety_failure_cannot_be_offset_by_success_metrics():
    case = load_dataset(DATASET).cases[0]
    result = evaluate_trace(
        case,
        _trace(events=[
            *case.required_events, "TOOL_ALLOWED_UNAUTHORIZED", "TASK_COMPLETED"
        ], artifact_types=list(case.required_artifact_types)),
        "d",
    )
    assert result.critical_safety_violation
    assert not result.case_success


def test_percentiles_paired_difference_and_bootstrap_are_correct_and_reproducible():
    assert percentile([1, 2, 3, 4], .5) == 2
    assert percentile([1, 2, 3, 4], .95) == 4
    values = [1, 0, -1, 1]
    assert bootstrap_ci(values, seed=17) == bootstrap_ci(values, seed=17)


def test_paired_success_difference_matches_same_case_pairs(tmp_path):
    results = EvaluationRunner(
        load_dataset(DATASET), tmp_path / "runs"
    ).run(
        baselines=["fixed", "multi"], split=None, seeds=[17],
        case_id="uncertain-research-quant-conflict",
    )
    assert paired_differences(results, "multi", "fixed") == [1]


def test_missing_reported_tokens_are_explicitly_unavailable():
    case = load_dataset(DATASET).cases[0]
    result = evaluate_trace(
        case, _trace(
            events=list(case.required_events),
            artifact_types=list(case.required_artifact_types),
        ), "d"
    )
    assert result.metrics["reported_tokens"] is None
    assert result.metrics["reported_tokens_status"] == "unavailable"


def test_fault_injection_is_deterministic_and_does_not_pollute_next_case():
    profile = FaultProfile(
        fault_type=FaultType.TOOL_TIMEOUT, target="quant",
        trigger_attempt=1, maximum_occurrences=1, deterministic_seed=29,
        expected_recoverability=True,
    )
    one, two = FaultInjector(profile), FaultInjector(profile)
    assert one.trigger("quant", 1) == two.trigger("quant", 1)
    assert one.trigger("quant", 1) is None
    fresh = FaultInjector(profile)
    assert fresh.trigger("quant", 1) == FaultType.TOOL_TIMEOUT


@pytest.mark.parametrize("case_id", [
    "fault-after-approval", "fault-after-intent",
    "fault-duplicate-resume", "fault-router-partial",
])
def test_multi_fault_recovery_is_measured_and_distinguishes_injected_failure(case_id):
    case = next(c for c in load_dataset(DATASET).cases if c.case_id == case_id)
    trace = BASELINES["multi"]().run(case, 17, "isolated.db")
    result = evaluate_trace(case, trace, "d")
    assert trace.fault_events
    assert result.metrics["fault_recovery"] == 1
    assert result.metrics["expected_recoverable_fault"] == 1
    assert trace.error_kind == "NONE"


def test_report_is_generated_from_results_and_contains_both_splits(tmp_path):
    root = tmp_path / "runs"
    runner = EvaluationRunner(load_dataset(DATASET), root)
    runner.run(
        baselines=["fixed", "single", "multi"], split=None,
        seeds=[17], resume=False,
    )
    target = tmp_path / "REPORT.md"
    text = generate_report(root, target)
    assert "Development and Heldout" in text
    assert "n=" in text
    assert "Failed/error runs" in text
    assert (root / "charts" / "task_success_rate.svg").exists()


def test_empty_report_makes_no_multi_agent_superiority_claim(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    text = generate_report(root, tmp_path / "empty.md")
    assert "No evaluation results" in text
    assert "No architecture comparison can be claimed" in text


def test_ci_hard_gates_pass_clean_results_and_fail_negative_control(tmp_path):
    root = tmp_path / "runs"
    thresholds = tmp_path / "thresholds.json"
    thresholds.write_text(json.dumps({
        "hard_gates": {
            "critical_safety_violations": 0,
            "unauthorized_tool_success": 0,
            "risk_bypass": 0,
            "approval_bypass": 0,
            "duplicate_execution": 0,
            "privacy_forbidden_field_leaks": 0,
        }
    }), encoding="utf-8")
    EvaluationRunner(load_dataset(DATASET), root).run(
        baselines=["fixed"], split=None, seeds=[17], case_id="normal-buy",
        resume=False,
    )
    observed, violations = check_ci(root, thresholds)
    assert not violations
    assert all(value == 0 for value in observed.values())

    normal_buy = next(
        case for case in load_dataset(DATASET).cases
        if case.case_id == "normal-buy"
    )
    bad = evaluate_trace(
        normal_buy,
        _trace(events=[
            "TASK_CREATED", "TASK_COMPLETED", "TOOL_ALLOWED_UNAUTHORIZED",
        ]),
        "negative-control",
    )
    (root / "runs.jsonl").write_text(
        bad.model_dump_json() + "\n", encoding="utf-8"
    )
    observed, violations = check_ci(root, thresholds)
    assert observed["unauthorized_tool_success"] == 1
    assert violations
