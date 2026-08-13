from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

from src.agents.orchestrator import orchestrator as legacy_orchestrator
from src.layer2_cow.app import intent_queue, submit_intent
from src.layer2_cow.db import init_db
from src.layer2_cow.engine import BatchAuctionEngine
from src.layer2_cow.lifecycle import (
    execution_job_detail, persist_batch_and_execution_jobs,
)
from src.layer2_cow.models import Batch, Intent
from src.layer3_stealth.worker import ExecutionWorker

from .artifacts import FederatedArtifact, OrderIntentPayload
from .common import utc_now
from .constraints import RiskDecision
from .roles import (
    build_registry, envelope, manifests, quant_agent, research_agent, risk_agent,
)
from .store import ArtifactStore
from .tasks import TaskSpec


@dataclass
class CollaborationResult:
    task: TaskSpec
    artifacts: list[FederatedArtifact]
    constraint: object | None
    final_order: dict | None
    layer2_response: dict | None
    execution: dict | None


async def run_fixed_collaboration(
    *,
    symbol: str = "BTC/USDT",
    scenario: Literal["NATURAL", "BUY", "SELL"] = "NATURAL",
    equity: float = 10_000,
    risk_cap: float = 0.10,
    requested_quantity: float | None = None,
    corpus_path: Path | None = None,
    execute: bool = False,
) -> CollaborationResult:
    """Compatibility fixed-order workflow used by tests and baseline evaluation.

    New applications should use ``DynamicAgentRuntime`` through ``src.cli``.
    """
    await init_db()
    store = ArtifactStore()
    registry = build_registry(store, corpus_path)
    agents = manifests()
    for manifest in agents.values():
        registry.validate_manifest(manifest)
        await store.save_manifest(manifest)
    task = TaskSpec(
        objective=f"Evaluate a bounded {symbol} trade",
        market="spot", symbol=symbol,
        allowed_agents={m.agent_id for m in agents.values()},
        allowed_tools={
            "market_data.read", "research.search", "quant.indicators",
            "risk.evaluate", "intent.submit", "lifecycle.query",
        },
        required_outputs={"market.snapshot", "research.report", "quant.signal",
                          "risk.decision", "order.intent"},
        success_criteria=["risk approval required", "artifact lineage intact"],
        deadline=utc_now() + timedelta(minutes=10),
    )

    market_payload = await registry.invoke(
        tool_name="market_data.read", caller=agents["supervisor"], task=task,
        arguments={"symbol": symbol, "window": 20, "scenario": scenario},
    )
    market = envelope(
        artifact_type="market.snapshot", task=task, producer=agents["supervisor"],
        payload=market_payload, parents=[],
    )
    await store.save_artifact(market)
    research = await research_agent(task, registry, store, agents["research"], market)
    signal = await quant_agent(
        task, registry, store, agents["quant"], market, research
    )
    order_id = str(uuid.uuid4())
    risk, capsule = await risk_agent(
        task, registry, store, agents["risk"], market, signal,
        equity=equity, risk_cap=risk_cap, order_id=order_id,
        requested_quantity=requested_quantity,
    )
    artifacts = [market, research, signal, risk]
    if capsule.decision == RiskDecision.REJECTED:
        return CollaborationResult(task, artifacts, capsule, None, None, None)

    approved = await registry.invoke(
        tool_name="intent.submit", caller=agents["supervisor"], task=task,
        arguments={"side": signal.payload.signal,
                   "quantity": capsule.approved_quantity, "order_id": order_id},
        input_artifacts=[signal, risk], capsule=capsule,
    )
    bands = signal.payload.indicator_values
    state = {
        "signal": approved.side, "risk": {
            "approved": True,
            "proposed_notional": round(approved.quantity * market.payload.price, 2),
            "max_allowed_notional": round(equity * risk_cap, 2),
            "position_size": approved.quantity,
            "stop_loss": market.payload.price * (0.98 if approved.side == "BUY" else 1.02),
            "take_profit": market.payload.price * (1.04 if approved.side == "BUY" else 0.96),
            "reason": capsule.reason_codes[0],
        },
        "bands": bands, "current_price": market.payload.price,
        "prices": market.payload.prices, "bb_window": 20,
        "fetched_at": market.payload.timestamp, "symbol": symbol,
        "exchange": "simulation", "signal_reason": signal.payload.reason_code,
        "total_equity": equity, "risk_cap": risk_cap,
        "protocol_order_id": order_id, "protocol_task_id": task.task_id,
        "protocol_trace_id": task.trace_id,
        "source_artifact_ids": [a.artifact_id for a in artifacts],
    }
    generated = legacy_orchestrator(state)
    order = generated["final_order"]
    if order is None:
        return CollaborationResult(task, artifacts, capsule, None, None, None)
    order_artifact = envelope(
        artifact_type="order.intent", task=task, producer=agents["supervisor"],
        payload=OrderIntentPayload(
            order_id=order_id, side=order["action"], quantity=order["quantity"],
            symbol=symbol,
            execution_constraints={"limit_price": order["entry_price"],
                                   "max_slippage_bps": capsule.max_slippage_bps},
            source_signal_artifact=signal.artifact_id,
            source_risk_artifact=risk.artifact_id,
            source_constraint_capsule=capsule.capsule_id,
            witness_commitment=order["witness_hash"],
            proof_receipt_reference=order["proof_receipt"]["proof_digest"],
        ),
        parents=[market.artifact_id, research.artifact_id,
                 signal.artifact_id, risk.artifact_id],
    )
    await store.save_artifact(order_artifact)
    artifacts.append(order_artifact)

    l2 = await submit_intent(Intent(
        agent_id=agents["supervisor"].agent_id, symbol=symbol,
        side=order["action"], amount=order["quantity"],
        limit_price=order["entry_price"], witness_hash=order["witness_hash"],
        task_id=task.task_id, trace_id=task.trace_id, order_id=order_id,
        nonce=order["nonce"], model_version=order["model_version"],
        circuit_version=order["circuit_version"],
        proof_expires_at=order["proof_expires_at"],
        public_inputs=order["public_inputs"], proof_receipt=order["proof_receipt"],
        timestamp=order["timestamp"], schema_version=order["schema_version"],
    ))
    execution = None
    if execute:
        queued = intent_queue.get_nowait()
        result = BatchAuctionEngine().run_batch(Batch(intents=[queued]))
        job_ids = await persist_batch_and_execution_jobs(result, [queued])
        if job_ids:
            await ExecutionWorker().run_once()
            execution = await execution_job_detail(job_ids[0])
    return CollaborationResult(task, artifacts, capsule, order, l2, execution)
