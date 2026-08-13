from __future__ import annotations

import os
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from src.agents.alpha import _compute_bands, _generate_signal
from src.agents.miner import _simulated_prices

from .artifacts import (
    FederatedArtifact, MarketSnapshotPayload, ResearchArtifactPayload,
    RiskDecisionPayload, SignalArtifactPayload,
)
from .common import utc_now
from .constraints import ConstraintCapsule, RiskDecision
from .errors import ProtocolError
from .manifests import AgentManifest
from .rag import (
    ConfiguredLLMProvider, DeterministicResearchProvider, KeywordRetriever,
    load_documents,
)
from .registry import ToolDefinition, ToolRegistry
from .store import ArtifactStore
from .tasks import TaskSpec


class _ToolInput(BaseModel):
    model_config = {"extra": "forbid"}


class MarketInput(_ToolInput):
    symbol: str
    window: int = Field(default=20, ge=2)
    seed_price: float = Field(default=65_000, gt=0)
    scenario: Literal["NATURAL", "BUY", "SELL"] = "NATURAL"
    random_seed: int = 42


class SearchInput(_ToolInput):
    query: str
    top_k: int = Field(default=3, ge=1, le=10)


class QuantInput(_ToolInput):
    window: int = Field(default=20, ge=2)
    std_mult: float = Field(default=2, gt=0)


class RiskInput(_ToolInput):
    side: str
    requested_quantity: float = Field(ge=0)
    price: float = Field(gt=0)
    order_id: str


class IntentInput(_ToolInput):
    side: str
    quantity: float = Field(gt=0)
    order_id: str


def manifests() -> dict[str, AgentManifest]:
    return {
        "research": AgentManifest(
            agent_id="research-agent", agent_type="RESEARCH", version="1.0",
            description="Local RAG research specialist",
            capabilities={"research:read"}, allowed_tools={"research.search"},
            accepted_artifact_types={"market.snapshot"},
            produced_artifact_types={"research.report"},
            private_context_types={"local_research_corpus"}, privacy_level="CONFIDENTIAL",
            disclosure_policy={"research.report": ["hypothesis", "sentiment", "citation_refs"]},
        ),
        "quant": AgentManifest(
            agent_id="quant-agent", agent_type="QUANT", version="1.0",
            description="Deterministic quantitative signal specialist",
            capabilities={"quant:compute"}, allowed_tools={"quant.indicators"},
            accepted_artifact_types={"market.snapshot", "research.report"},
            produced_artifact_types={"quant.signal"}, private_context_types={"strategy_config"},
            privacy_level="INTERNAL",
        ),
        "risk": AgentManifest(
            agent_id="risk-policy-agent", agent_type="RISK", version="1.0",
            description="Private deterministic risk policy",
            capabilities={"risk:evaluate"}, allowed_tools={"risk.evaluate"},
            accepted_artifact_types={"market.snapshot", "quant.signal"},
            produced_artifact_types={"risk.decision"},
            private_context_types={"account_constraints", "risk_policy"},
            privacy_level="RESTRICTED",
        ),
        "supervisor": AgentManifest(
            agent_id="supervisor-agent", agent_type="SUPERVISOR", version="1.0",
            description="Fixed-order artifact coordinator",
            capabilities={"market:read", "intent:submit", "lifecycle:read"},
            allowed_tools={"market_data.read", "intent.submit", "lifecycle.query"},
            accepted_artifact_types={"market.snapshot", "research.report", "quant.signal", "risk.decision"},
            produced_artifact_types={"intent.proposed", "order.intent"},
            private_context_types=set(),
            privacy_level="INTERNAL",
        ),
    }


def build_registry(store: ArtifactStore, corpus_path: Path | None = None) -> ToolRegistry:
    registry = ToolRegistry(store)
    corpus = corpus_path or Path(os.getenv(
        "RAG_CORPUS_PATH", Path(__file__).with_name("research_corpus")
    ))
    retriever = KeywordRetriever(load_documents(corpus))
    def market_data(args, _):
        prices = _simulated_prices(
            args.window + 20,
            args.seed_price,
            seed=args.random_seed,
        )
        bands = _compute_bands(prices, args.window, 2)
        if args.scenario == "BUY":
            prices[-1] = bands["lower"] * 0.98
        elif args.scenario == "SELL":
            prices[-1] = bands["upper"] * 1.02
        return MarketSnapshotPayload(
            symbol=args.symbol, timestamp=int(utc_now().timestamp() * 1000),
            price=prices[-1], prices=prices, data_source="deterministic-simulation",
            freshness_ms=0, simulated=True,
        )
    registry.register(ToolDefinition(
        "market_data.read", "1.0", "Deterministic offline market data", MarketInput,
        MarketSnapshotPayload, {"market:read"}, set(), 5, "READ", False,
        market_data,
    ))
    registry.register(ToolDefinition(
        "research.search", "1.0", "Local untrusted-document retrieval", SearchInput,
        None, {"research:read"}, {"market.snapshot"}, 5, "READ", False,
        lambda args, _: retriever.search(args.query, args.top_k),
    ))
    def quant(args, artifacts):
        market = next(a for a in artifacts if a.artifact_type == "market.snapshot")
        bands = _compute_bands(market.payload.prices, args.window, args.std_mult)
        signal, _ = _generate_signal(market.payload.price, bands)
        return SignalArtifactPayload(
            signal=signal, indicator_values=dict(bands), strategy_version="bb-v1",
            confidence=min(1, bands["bandwidth"]), reason_code=f"BB_{signal}",
            evidence_artifact_ids=[a.artifact_id for a in artifacts],
            data_snapshot_id=market.artifact_id,
        )
    registry.register(ToolDefinition(
        "quant.indicators", "1.0", "Bollinger indicator calculation", QuantInput,
        SignalArtifactPayload, {"quant:compute"},
        {"market.snapshot", "research.report"}, 5, "NONE", False, quant,
    ))
    registry.register(ToolDefinition(
        "risk.evaluate", "1.0", "Private risk policy evaluation", RiskInput,
        None, {"risk:evaluate"}, {"market.snapshot", "quant.signal"}, 5, "NONE", False,
        lambda args, _: args,
    ))
    registry.register(ToolDefinition(
        "intent.submit", "1.0", "Authorize an approved intent", IntentInput,
        IntentInput, {"intent:submit"}, {"quant.signal", "risk.decision"}, 10,
        "WRITE", True, lambda args, _: args,
    ))
    registry.register(ToolDefinition(
        "lifecycle.query", "1.0", "Read lifecycle audit", IntentInput,
        IntentInput, {"lifecycle:read"}, set(), 5, "READ", False,
        lambda args, _: args,
    ))
    return registry


def envelope(*, artifact_type: str, task: TaskSpec, producer: AgentManifest,
             payload, parents: list[str], evidence: list[str] | None = None,
             confidence: float = 1.0) -> FederatedArtifact:
    return FederatedArtifact(
        artifact_type=artifact_type, task_id=task.task_id, trace_id=task.trace_id,
        producer_agent_id=producer.agent_id, producer_version=producer.version,
        payload=payload, parent_artifact_ids=parents, evidence_refs=evidence or [],
        model_version="offline-v1", tool_versions={}, confidence=confidence,
        expires_at=min(task.deadline, utc_now() + timedelta(minutes=15)),
        privacy_label="INTERNAL", disclosure_fields=list(type(payload).model_fields),
    )


async def research_agent(task, registry, store, manifest, market):
    run = await store.start_run(task.task_id, task.trace_id, manifest, [market.artifact_id])
    chunks = await registry.invoke(
        tool_name="research.search", caller=manifest, task=task,
        arguments={"query": f"{task.symbol} market regime",
                   "top_k": int(os.getenv("RAG_TOP_K", "3"))},
        input_artifacts=[market],
    )
    try:
        provider = (
            ConfiguredLLMProvider()
            if os.getenv("RESEARCH_MODE", "offline").casefold() == "llm"
            else DeterministicResearchProvider()
        )
        payload = provider.generate_structured(
            evidence=chunks, output_schema=ResearchArtifactPayload
        )
    except Exception as exc:
        raise ProtocolError(
            "RESEARCH_PROVIDER_ERROR",
            f"structured research generation failed: {type(exc).__name__}",
        ) from exc
    artifact = envelope(
        artifact_type="research.report", task=task, producer=manifest,
        payload=payload, parents=[market.artifact_id],
        evidence=[c.chunk_id for c in chunks], confidence=payload.confidence,
    )
    await store.save_artifact(artifact)
    await store.finish_run(run, [artifact.artifact_id])
    return artifact


async def quant_agent(task, registry, store, manifest, market, research):
    run = await store.start_run(task.task_id, task.trace_id, manifest,
                                [market.artifact_id, research.artifact_id])
    payload = await registry.invoke(
        tool_name="quant.indicators", caller=manifest, task=task,
        arguments={"window": 20, "std_mult": 2},
        input_artifacts=[market, research],
    )
    artifact = envelope(
        artifact_type="quant.signal", task=task, producer=manifest,
        payload=payload, parents=[market.artifact_id, research.artifact_id],
        confidence=payload.confidence,
    )
    await store.save_artifact(artifact)
    await store.finish_run(run, [artifact.artifact_id])
    return artifact


async def risk_agent(task, registry, store, manifest, market, signal, *,
                     equity: float, risk_cap: float, order_id: str,
                     requested_quantity: float | None = None):
    run = await store.start_run(task.task_id, task.trace_id, manifest,
                                [market.artifact_id, signal.artifact_id])
    side = signal.payload.signal
    cap_quantity = max(0.0, equity * risk_cap / market.payload.price)
    requested = requested_quantity or cap_quantity
    await registry.invoke(
        tool_name="risk.evaluate", caller=manifest, task=task,
        arguments={"side": side, "requested_quantity": requested,
                   "price": market.payload.price, "order_id": order_id},
        input_artifacts=[market, signal],
    )
    decision = (
        RiskDecision.REJECTED if side == "HOLD" or cap_quantity <= 0
        else RiskDecision.APPROVED_WITH_CHANGES if requested > cap_quantity
        else RiskDecision.APPROVED
    )
    approved = min(requested, cap_quantity) if decision != RiskDecision.REJECTED else 0
    capsule = ConstraintCapsule(
        task_id=task.task_id, order_id=order_id, producer_agent_id=manifest.agent_id,
        decision=decision, reason_codes=[
            "HOLD_NO_TRADE" if side == "HOLD"
            else "RISK_INPUT_INVALID" if cap_quantity <= 0
            else "QUANTITY_CLIPPED" if decision == RiskDecision.APPROVED_WITH_CHANGES
            else "WITHIN_CAP"
        ],
        allowed_side=None if side == "HOLD" else side, approved_quantity=approved,
        policy_version="risk-v1", expires_at=min(task.deadline, utc_now() + timedelta(minutes=5)),
    )
    payload = RiskDecisionPayload(
        decision=decision.value, approved_side=capsule.allowed_side,
        approved_quantity=approved, reason_codes=capsule.reason_codes,
        constraint_capsule_id=capsule.capsule_id, policy_version=capsule.policy_version,
    )
    artifact = envelope(
        artifact_type="risk.decision", task=task, producer=manifest, payload=payload,
        parents=[market.artifact_id, signal.artifact_id],
    )
    await store.save_artifact(artifact)
    await store.finish_run(run, [artifact.artifact_id])
    return artifact, capsule
