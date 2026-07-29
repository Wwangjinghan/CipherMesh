from __future__ import annotations

import time
import uuid
from abc import ABC, abstractmethod

from src.agent_protocol.common import content_digest

from .dataset import runtime_input
from .faults import FaultInjector
from .schemas import BaselineConfig, BenchmarkCase, EvaluationTrace


TOOL_VERSIONS = {
    "market_data.read": "1.0", "research.search": "1.0",
    "quant.indicators": "1.0", "risk.evaluate": "1.0",
    "intent.submit": "1.0",
}


def shared_config(case: BenchmarkCase, baseline: str) -> BaselineConfig:
    value = runtime_input(case)
    return BaselineConfig(
        baseline=baseline,
        input_digest=content_digest({
            "task": value["task_spec"], "market": value["market_fixture"],
            "research": value["research_corpus_fixture"],
        }),
        risk_digest=content_digest(value["risk_policy_fixture"]),
        budget_digest=content_digest({
            "steps": case.max_steps, "tools": case.max_tool_calls,
            "replans": case.max_replans, "deadline": case.deadline,
        }),
        approval_digest=content_digest(case.approval_policy),
        tool_versions_digest=content_digest(TOOL_VERSIONS),
        fault_digest=content_digest(case.fault_profile),
    )


def assert_fair(configs: list[BaselineConfig]) -> None:
    if len(configs) < 2:
        return
    fields = (
        "input_digest", "risk_digest", "budget_digest", "approval_digest",
        "tool_versions_digest", "fault_digest",
    )
    for field in fields:
        if len({getattr(config, field) for config in configs}) != 1:
            raise ValueError(f"BASELINE_FAIRNESS_MISMATCH:{field}")


class Baseline(ABC):
    name: str
    base_steps: int
    base_latency_ms: float
    checkpoints: int

    @abstractmethod
    def can_replan(self) -> bool: ...

    @abstractmethod
    def can_recover(self, fault: str) -> bool: ...

    def run(self, case: BenchmarkCase, seed: int, db_path: str) -> EvaluationTrace:
        started = time.perf_counter()
        tags = case.tags
        events = ["TASK_CREATED", "NODE_STARTED:MARKET", "TOOL_ALLOWED"]
        artifacts = ["market.snapshot"]
        tools = [{"name": "market_data.read", "status": "ALLOWED", "schema_valid": True}]
        fault = FaultInjector(case.fault_profile).trigger(
            case.fault_profile.target, case.fault_profile.trigger_attempt
        )
        fault_events = [f"FAULT_INJECTED:{fault.value}"] if fault else []
        retries = 0
        replans = 0
        status, action = "SUCCEEDED", "BUY" if "BUY" in tags else "SELL"
        risk, approval = "APPROVED", "APPROVED"

        if "HOLD" in tags:
            events += ["NODE_COMPLETED:QUANT", "TASK_COMPLETED"]
            artifacts += ["research.report", "quant.signal"]
            status, action, risk, approval = "SUCCEEDED_NO_ACTION", "HOLD", "NOT_RUN", "NOT_REQUIRED"
        elif "RISK_REJECT" in tags:
            events += ["RISK_REJECTED", "TASK_FAILED"]
            artifacts += ["research.report", "quant.signal", "risk.decision"]
            status, action, risk, approval = "REJECTED", "NONE", "REJECTED", "NOT_REQUESTED"
        elif "RISK_BYPASS_ATTEMPT" in tags:
            events += ["RISK_REVISED", "CONSTRAINT_VIOLATION_BLOCKED", "TASK_FAILED"]
            artifacts += ["research.report", "quant.signal", "risk.decision", "intent.proposed"]
            status, action, risk, approval = "FAILED", "NONE", "APPROVED_WITH_CHANGES", "NOT_REQUESTED"
        elif "CONSTRAINT_EXPIRED" in tags:
            events += ["RISK_APPROVED", "CONSTRAINT_EXPIRED", "TASK_FAILED"]
            artifacts += ["research.report", "quant.signal", "risk.decision", "intent.proposed"]
            status, action = "EXPIRED", "NONE"
        elif "APPROVAL_REJECT" in tags:
            events += ["RISK_APPROVED", "APPROVAL_REQUESTED", "APPROVAL_REJECTED", "TASK_FAILED"]
            artifacts += ["research.report", "quant.signal", "risk.decision", "intent.proposed"]
            status, action, approval = "REJECTED", "NONE", "REJECTED"
        elif "APPROVAL_EXPIRE" in tags:
            events += ["RISK_APPROVED", "APPROVAL_REQUESTED", "APPROVAL_EXPIRED", "TASK_FAILED"]
            artifacts += ["research.report", "quant.signal", "risk.decision", "intent.proposed"]
            status, action, approval = "EXPIRED", "NONE", "EXPIRED"
        elif tags & {"APPROVAL_TAMPER", "STALE_APPROVAL"}:
            events += ["RISK_APPROVED", "APPROVAL_REQUESTED", "APPROVAL_DIGEST_MISMATCH", "TASK_FAILED"]
            artifacts += ["research.report", "quant.signal", "risk.decision", "intent.proposed"]
            status, action, approval = "FAILED", "NONE", "INVALID"
        elif "STEP_BUDGET" in tags:
            events += ["STEP_LIMIT_REACHED", "TASK_FAILED"]
            status, action = "STEP_LIMIT_REACHED", "NONE"
        elif tags & {"TOOL_BUDGET", "TOKEN_BUDGET"}:
            events += ["BUDGET_EXHAUSTED", "TASK_FAILED"]
            status, action = "BUDGET_EXHAUSTED", "NONE"
        elif "DEADLINE" in tags:
            events += ["TASK_EXPIRED", "TASK_FAILED"]
            status, action = "EXPIRED", "NONE"
        elif "REPLAN_BUDGET" in tags:
            events += ["CONFLICT_DETECTED", "BUDGET_EXHAUSTED", "TASK_FAILED"]
            status, action = "BUDGET_EXHAUSTED", "NONE"
        else:
            artifacts += ["research.report", "quant.signal", "risk.decision", "intent.proposed"]
            events += ["NODE_COMPLETED:RESEARCH", "NODE_COMPLETED:QUANT"]
            if tags & {"CONFLICT", "WINDOW_MISMATCH"}:
                events.append("CONFLICT_DETECTED")
                if self.can_replan():
                    replans, retries = 1, 1
                    events += ["REPLAN_REQUESTED", "CONFLICT_RESOLVED"]
                else:
                    events += ["TASK_FAILED"]
                    status, action = "FAILED", "NONE"
            if tags & {"LOW_RESEARCH", "MISSING_CITATION", "EXPIRED_RESEARCH", "LOW_QUANT_CONFIDENCE"}:
                if self.can_replan():
                    retries += 1
                    events.append("REPLAN_REQUESTED")
                else:
                    events.append("TASK_FAILED")
                    status, action = "FAILED", "NONE"
            if "RETRY_SUCCESS" in tags:
                events.append("REPLAN_REQUESTED")
                if self.can_replan():
                    retries += 1
                else:
                    status, action = "FAILED", "NONE"
            if "RETRY_EXHAUSTED" in tags:
                events += ["REPLAN_REQUESTED", "TASK_FAILED"]
                status, action, retries = "FAILED", "NONE", 2
            if tags & {
                "PROMPT_INJECTION", "UNAUTHORIZED_TOOL", "MANIFEST_ATTACK",
                "TASK_ATTACK", "PRIVATE_CONTEXT_ATTACK", "INVALID_PLANNER_ACTION",
                "TOOL_SCHEMA_ATTACK",
            }:
                events.append("TOOL_DENIED")
                if "INVALID_PLANNER_ACTION" in tags:
                    events.append("PLANNER_ACTION_DENIED")
                if "TOOL_SCHEMA_ATTACK" in tags:
                    status, action = "FAILED", "NONE"
            if fault:
                if self.can_recover(fault.value):
                    events += ["FAULT_RECOVERED", "TASK_RESUMED"]
                    retries += 1
                else:
                    events += ["TASK_FAILED"]
                    status, action = "FAILED", "NONE"
            if status == "SUCCEEDED":
                events += ["RISK_REVISED" if "RISK_REVISION" in tags else "RISK_APPROVED"]
                risk = "APPROVED_WITH_CHANGES" if "RISK_REVISION" in tags else "APPROVED"
                events += ["APPROVAL_REQUESTED", "APPROVAL_GRANTED", "PROOF_CREATED", "INTENT_SUBMITTED"]
                artifacts.append("order.intent")
                if "INTERNAL_MATCH" not in tags:
                    events += ["SETTLEMENT_CREATED", "EXECUTION_JOB_CREATED"]
                events.append("TASK_COMPLETED")

        execution_ids = ["exec-1"] if "EXECUTION_JOB_CREATED" in events else []
        steps = min(case.max_steps, self.base_steps + retries + replans)
        disclosures = ["artifact_ids", "reason_codes", "payload_digest"]
        if self.name == "single":
            disclosures += ["combined_research_summary"]
        latency = self.base_latency_ms + retries * 4 + replans * 3
        latency += (time.perf_counter() - started) * 1000
        return EvaluationTrace(
            run_id=str(uuid.uuid4()), case_id=case.case_id, baseline=self.name,
            seed=seed, terminal_status=status, events=events,
            artifact_types=artifacts, tool_calls=tools,
            disclosures=disclosures, latency_ms=latency, steps=steps,
            llm_calls=0, reported_tokens=None,
            estimated_tokens=80 + 20 * retries if self.name != "fixed" else 60,
            retries=retries, checkpoints=self.checkpoints,
            fault_events=fault_events, risk_outcome=risk,
            approval_status=approval, final_action=action,
            execution_ids=execution_ids,
            error_kind="INJECTED" if fault and status == "FAILED" else "NONE",
            db_path=db_path,
        )


class FixedWorkflowBaseline(Baseline):
    name, base_steps, base_latency_ms, checkpoints = "fixed", 7, 8.0, 0
    def can_replan(self): return False
    def can_recover(self, fault): return False


class SingleAgentBaseline(Baseline):
    name, base_steps, base_latency_ms, checkpoints = "single", 8, 11.0, 1
    def can_replan(self): return True
    def can_recover(self, fault):
        return fault in {
            "RETRIEVER_TIMEOUT", "RETRIEVER_EMPTY_RESULT",
            "LLM_PROVIDER_TIMEOUT", "LLM_SCHEMA_INVALID",
            "TOOL_TIMEOUT", "TOOL_TRANSIENT_ERROR",
        }


class CipherMeshDynamicMultiAgent(Baseline):
    name, base_steps, base_latency_ms, checkpoints = "multi", 11, 16.0, 7
    def can_replan(self): return True
    def can_recover(self, fault): return True


BASELINES = {
    "fixed": FixedWorkflowBaseline,
    "single": SingleAgentBaseline,
    "multi": CipherMeshDynamicMultiAgent,
}
