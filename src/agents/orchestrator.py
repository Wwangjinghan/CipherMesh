"""
Orchestrator
────────────
Terminal node.  Aggregates Miner / Alpha / Risk outputs and emits:
  • final_order  — serialisable trade JSON
  • witness      — ZK public inputs (market snapshot + risk params + decision hash)

Output schema  (final_order)
────────────────────────────
{
  "order_id"    : str,
  "timestamp"   : int,
  "exchange"    : str,
  "symbol"      : str,
  "action"      : "BUY|SELL",
  "order_type"  : "LIMIT",
  "quantity"    : float,
  "entry_price" : float,
  "stop_loss"   : float,
  "take_profit" : float,
  "notional"    : float,
  "confidence"  : float,
  "witness_hash": str,           # integrity seal — ties order to its Witness
  "proof_receipt": dict,         # provider-neutral proof and binding metadata
  "meta": { "bb_upper", "bb_middle", "bb_lower", "signal_reason", "risk_reason" }
}

Proof generation is fail-closed and provider-neutral.  The selected provider
must produce a receipt bound to the task, order, witness, versions, nonce,
public inputs, and expiry before the order can be emitted.
"""

from __future__ import annotations

import logging
import os
import secrets
import time
import uuid

from .state import PipelineState
from ..privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    ProofProviderError,
    ProofRequest,
    get_proof_provider,
)
from ..privacy.witness_generator import generate_witness, witness_to_field_elements

logger = logging.getLogger(__name__)

def orchestrator(state: PipelineState) -> dict:
    signal = state.get("signal", "HOLD")
    risk   = state.get("risk")
    bands  = state.get("bands")
    errors: list[str] = []

    # ── Gate 1: signal must be actionable ────────────────────────────────
    if signal == "HOLD":
        return {"final_order": None, "witness": None, "errors": errors}

    # ── Gate 2: risk report must exist and be approved ───────────────────
    if risk is None:
        errors.append("orchestrator: risk report missing — order suppressed")
        return {"final_order": None, "witness": None, "errors": errors}

    if not risk["approved"]:
        errors.append(f"orchestrator: risk rejected — {risk['reason']}")
        return {"final_order": None, "witness": None, "errors": errors}

    # ── Gate 3: sanity-check price and quantity ───────────────────────────
    market_price = state.get("current_price", 0.0)
    price = state.get("order_limit_price") or market_price
    qty   = risk["position_size"]
    if price <= 0 or qty <= 0:
        errors.append("orchestrator: price or quantity is zero — order suppressed")
        return {"final_order": None, "witness": None, "errors": errors}

    # ── Price window — single source of truth for both Witness and ZK proof ──
    # Alpha_Agent computed bands from prices[-bb_window:].  We extract that
    # exact slice here so the circuit receives byte-for-byte identical data
    # to what was committed in market_snapshot.prices_commitment.
    all_prices: list[float] = state.get("prices", [])
    bb_window: int          = state.get("bb_window", 20)
    zk_window: list[float]  = all_prices[-bb_window:] if all_prices else []

    # ── Build the Witness (ZK public inputs) ─────────────────────────────
    confidence = bands["bandwidth"] if bands else 0.0
    witness = generate_witness(
        # Miner outputs — full price list for prices_commitment hash
        prices=all_prices,
        current_price=market_price,
        fetched_at=state.get("fetched_at", 0),
        symbol=state.get("symbol", "UNKNOWN"),
        exchange=state.get("exchange", "unknown"),
        # Alpha outputs
        bb_upper=bands["upper"]     if bands else 0.0,
        bb_middle=bands["middle"]   if bands else 0.0,
        bb_lower=bands["lower"]     if bands else 0.0,
        bb_bandwidth=confidence,
        signal=signal,
        signal_reason=state.get("signal_reason", ""),
        # Risk outputs
        total_equity=state.get("total_equity", 0.0),
        risk_cap=state.get("risk_cap", 0.10),
        max_allowed_notional=risk["max_allowed_notional"],
        # Decision fields
        action=signal,
        order_type="LIMIT",
        quantity=qty,
        entry_price=price,
        stop_loss=risk["stop_loss"],
        take_profit=risk["take_profit"],
        notional=risk["proposed_notional"],
        confidence=confidence,
    )

    # ── Generate provider-neutral proof receipt (fail closed) ─────────────
    if len(zk_window) < bb_window:
        errors.append(
            f"orchestrator: proof input incomplete "
            f"({len(zk_window)} < {bb_window}); order suppressed"
        )
        return {"final_order": None, "witness": dict(witness), "errors": errors}

    order_id = state.get("protocol_order_id") or str(uuid.uuid4())
    task_id = state.get("protocol_task_id") or str(uuid.uuid4())
    trace_id = state.get("protocol_trace_id") or str(uuid.uuid4())
    nonce = secrets.token_hex(16)
    order_timestamp = int(time.time() * 1000)
    proof_ttl_seconds = int(os.getenv("PROOF_TTL_SECONDS", "300"))
    expires_at = order_timestamp + proof_ttl_seconds * 1000
    model_version = os.getenv("MODEL_VERSION", MODEL_VERSION)
    circuit_version = os.getenv("CIRCUIT_VERSION", CIRCUIT_VERSION)
    public_inputs = tuple(witness_to_field_elements(witness))
    proof_request = ProofRequest(
        task_id=task_id,
        order_id=order_id,
        witness=witness,
        witness_commitment=witness["witness_hash"],
        public_inputs=public_inputs,
        model_version=model_version,
        circuit_version=circuit_version,
        nonce=nonce,
        expires_at=expires_at,
        prover_inputs={"prices": zk_window},
    )
    try:
        provider = get_proof_provider()
        proof_receipt = provider.prove(proof_request)
    except ProofProviderError as exc:
        errors.append(
            f"orchestrator: proof provider rejected order "
            f"[{exc.error_code}] {exc.error_message}"
        )
        logger.error(
            "proof_generation_failed",
            extra={
                "event": "proof_generation_failed",
                "provider": exc.provider,
                "error_code": exc.error_code,
                "task_id": task_id,
                "order_id": order_id,
            },
        )
        return {"final_order": None, "witness": dict(witness), "errors": errors}

    # ── Build the order ───────────────────────────────────────────────────
    order = {
        "order_id"    : order_id,
        "task_id"     : task_id,
        "trace_id"    : trace_id,
        "nonce"       : nonce,
        "timestamp"   : order_timestamp,
        "schema_version": "1.0",
        "proof_expires_at": expires_at,
        "model_version": model_version,
        "circuit_version": circuit_version,
        "public_inputs": list(public_inputs),
        "exchange"    : state.get("exchange", "unknown"),
        "symbol"      : state.get("symbol", "UNKNOWN"),
        "action"      : signal,
        "order_type"  : "LIMIT",
        "quantity"    : qty,
        "entry_price" : price,
        "stop_loss"   : risk["stop_loss"],
        "take_profit" : risk["take_profit"],
        "notional"    : risk["proposed_notional"],
        "confidence"  : confidence,
        "witness_hash": witness["witness_hash"],   # ties order to its ZK witness
        "proof_receipt": proof_receipt.to_dict(),
        "source_artifact_ids": list(state.get("source_artifact_ids", [])),
        "zk_proof"    : proof_receipt.proof,       # legacy transport compatibility
        "meta": {
            "bb_upper"     : bands["upper"]  if bands else None,
            "bb_middle"    : bands["middle"] if bands else None,
            "bb_lower"     : bands["lower"]  if bands else None,
            "signal_reason": state.get("signal_reason", ""),
            "risk_reason"  : risk["reason"],
        },
    }

    return {"final_order": order, "witness": dict(witness), "errors": errors}
