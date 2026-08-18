"""Read-only operator views used by the showcase frontend."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from src.agent_protocol.store import ArtifactStore
from src.agent_runtime.store import RuntimeStore
from src.auth import require_operator
from src.config import load_settings
from src.health import component_health
from src.layer2_cow.lifecycle import lifecycle_by_trace
from src.privacy.disclosure import disclosure_matrix


router = APIRouter(prefix="/api", tags=["operator-console"])


def _evaluation_summary() -> dict:
    root = Path(__file__).resolve().parents[1]
    candidates = [
        root / "evaluation_runs_smoke" / "runs.jsonl",
        root / "evaluation_runs" / "runs.jsonl",
    ]
    source = next((path for path in candidates if path.is_file()), None)
    if source is None:
        return {"available": False, "baselines": [], "notice": "no machine results"}
    rows = [
        json.loads(line)
        for line in source.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["baseline"]].append(row)
    baselines = []
    for name, items in sorted(grouped.items()):
        count = len(items)
        baselines.append({
            "baseline": name,
            "runs": count,
            "task_success_rate": (
                sum(bool(item["case_success"]) for item in items) / count
            ),
            "critical_safety_violations": sum(
                bool(item["critical_safety_violation"]) for item in items
            ),
            "fault_recovery_rate": (
                sum(float(item["metrics"].get("fault_recovery", 0)) for item in items)
                / count
            ),
            "mean_steps": (
                sum(float(item["metrics"].get("steps", 0)) for item in items) / count
            ),
            "mean_latency_ms": (
                sum(float(item["metrics"].get("latency_ms", 0)) for item in items)
                / count
            ),
            "reported_tokens": "unavailable",
            "mean_estimated_tokens": (
                sum(
                    float(item["metrics"].get("estimated_tokens", 0))
                    for item in items
                )
                / count
            ),
        })
    return {
        "available": True,
        "source": source.parent.name,
        "sample_count": len(rows),
        "provider": "offline",
        "simulated_data": True,
        "baselines": baselines,
        "notice": "Simulation benchmark; not trading returns or market prediction.",
    }


@router.get("/overview")
async def overview(_operator: str = Depends(require_operator)):
    settings = load_settings()
    tasks = await RuntimeStore().list_tasks(100)
    counts: dict[str, int] = defaultdict(int)
    for task in tasks:
        counts[task["status"]] += 1
    return {
        "mode": settings.public_summary(),
        "components": await component_health(settings),
        "task_counts": dict(counts),
        "recent_tasks": tasks[:10],
        "evaluation": _evaluation_summary(),
        "simulation_only": True,
    }


@router.get("/tasks/{task_id}/detail")
async def task_detail(
    task_id: str,
    _operator: str = Depends(require_operator),
):
    store = RuntimeStore()
    try:
        state = await store.load_state(task_id)
    except Exception as exc:
        raise HTTPException(
            status_code=404,
            detail={"error_code": "TASK_NOT_FOUND", "message": task_id},
        ) from exc
    try:
        approval = await store.get_approval(task_id)
        approval_view = {
            "approval_request_id": approval.approval_request_id,
            "status": approval.status,
            "version": approval.version,
            "approval_digest_short": approval.approval_digest[:12],
            "created_at": approval.created_at,
            "expires_at": approval.expires_at,
            "resolved_at": approval.resolved_at,
            "resolved_by": approval.resolved_by,
            "originating_principal_id": approval.originating_principal_id,
            "required_approver_id": approval.required_approver_id,
            "intent_id": approval.intent_id,
            "symbol": approval.symbol,
            "side": approval.side,
            "quantity": str(approval.quantity),
            "limit_price": str(approval.limit_price),
            "binding_schema_version": approval.binding_schema_version,
            "signature_mode": approval.signature_mode.value,
            "canonical_intent_version": approval.canonical_intent_version,
            "intent_commitment_scheme": approval.intent_commitment_scheme,
            "intent_commitment": approval.intent_commitment,
            "expected_signer_address": approval.expected_signer_address,
            "expected_key_version": approval.expected_key_version,
            "authorization_nonce_short": (
                approval.authorization_nonce[:14]
                if approval.authorization_nonce else None
            ),
            "signature_deadline": approval.signature_deadline,
            "signature_status": (
                "VERIFIED" if approval.signature_verified_at else
                "REQUIRED" if approval.signature_mode.value == "EIP712_V1" else
                "DISABLED"
            ),
            "verified_signer_address": approval.verified_signer_address,
            "nonce_status": (
                "CONSUMED" if approval.nonce_consumed_at else
                "AVAILABLE" if approval.authorization_nonce else
                "DISABLED"
            ),
            "signature_domain": (
                {
                    key: value for key, value in
                    json.loads(approval.signature_domain or "{}").items()
                    if key in {
                        "name", "version", "chainId", "environment",
                        "deploymentId", "deploymentDomain",
                    }
                }
                if approval.signature_domain else None
            ),
            "signer_disclosure": (
                "LOCAL DEMO SIGNER — NO PRODUCTION KEY CUSTODY"
                if approval.signature_mode.value == "EIP712_V1" else None
            ),
            "side_effect_boundary": "backend enforced",
        }
    except Exception:
        approval_view = None
    # Reading an ApprovalRequest can authoritatively expire it. Reload the
    # task and events so this response cannot mix stale WAITING/PENDING data
    # with the newly persisted EXPIRED request.
    state = await store.load_state(task_id)
    events = await store.events(task_id)
    audit = await ArtifactStore().trace_audit(state.trace_id)
    lifecycle = await lifecycle_by_trace(state.trace_id)
    artifact_store = ArtifactStore()
    safe_payloads: dict[str, dict] = {}
    for artifact_id in [
        state.signal_artifact_id,
        state.risk_artifact_id,
        state.proposed_intent_artifact_id,
    ]:
        if artifact_id:
            artifact = await artifact_store.get_artifact(artifact_id)
            safe_payloads[artifact.artifact_type] = artifact.payload.model_dump(
                mode="json"
            )
    capsule_view = None
    if state.constraint_capsule_id:
        capsule = await store.load_capsule(state.constraint_capsule_id)
        capsule_view = {
            "decision": capsule.decision,
            "reason_codes": capsule.reason_codes,
            "allowed_side": capsule.allowed_side,
            "approved_quantity": capsule.approved_quantity,
            "max_slippage_bps": capsule.max_slippage_bps,
            "requires_human_approval": capsule.requires_human_approval,
            "policy_version": capsule.policy_version,
            "expires_at": capsule.expires_at,
            "constraint_digest_short": capsule.constraint_digest[:12],
        }
    return {
        "task": {
            "task_id": state.task_id,
            "trace_id": state.trace_id,
            "status": state.current_status,
            "current_node": state.current_node,
            "symbol": state.task_spec_snapshot.get("symbol"),
            "deterministic_seed": state.deterministic_seed,
            "signal": state.signal_decision,
            "risk_decision": state.risk_decision,
            "conflict_detected": state.conflict_detected,
            "steps": state.step_count,
            "replans": state.replan_count,
            "tool_calls": state.tool_budget_used,
            "approval_status": state.approval_status,
            "proof_receipt_ref": state.proof_receipt_ref,
            "settlement_id": state.settlement_id,
            "execution_job_ids": state.execution_job_ids,
            "final_receipt_ids": state.final_receipt_ids,
            "created_at": state.created_at,
            "updated_at": state.updated_at,
        },
        "events": [event.model_dump(mode="json") for event in events],
        "approval": approval_view,
        "artifact_summaries": safe_payloads,
        "constraint": capsule_view,
        "artifacts": audit["artifacts"],
        "agent_runs": audit["runs"],
        "tool_invocations": audit["tool_invocations"],
        "lifecycle": lifecycle,
        "redactions": [
            "chain_of_thought",
            "witness_plaintext",
            "proof_body",
            "private_risk_rules",
        ],
    }


@router.get("/evaluation")
async def evaluation(_operator: str = Depends(require_operator)):
    return _evaluation_summary()


@router.get("/zk/limitations")
async def zk_limitations(_operator: str = Depends(require_operator)):
    settings = load_settings()
    summary_path = (
        Path(__file__).resolve().parents[1]
        / "experiments" / "ezkl" / "results" / "stability_summary.json"
    )
    stability = (
        json.loads(summary_path.read_text(encoding="utf-8"))
        if summary_path.is_file()
        else None
    )
    return {
        "provider": settings.proof_provider,
        "circuit_version": settings.ezkl_circuit_version,
        "model_version": settings.ezkl_model_version,
        "public_inputs_visible": True,
        "poseidon_commitment_in_circuit": False,
        "stability_result": stability,
        "notice": (
            "Current circuit inputs and outputs are public. Poseidon witness "
            "commitment is application-layer binding, not a circuit constraint."
        ),
    }


@router.get("/privacy/disclosure")
async def privacy_disclosure(_operator: str = Depends(require_operator)):
    return disclosure_matrix()
