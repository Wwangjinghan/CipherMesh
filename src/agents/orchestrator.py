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
  "zk_proof"    : str | None,    # hex-encoded proof bytes, or None if ZK skipped
  "meta": { "bb_upper", "bb_middle", "bb_lower", "signal_reason", "risk_reason" }
}

ZK proof generation
───────────────────
When zk_artifacts/pk.key exists the orchestrator calls EzklManager.gen_zk_proof()
with exactly the same price window that Alpha_Agent used for band calculation
(prices[-bb_window:]).  This guarantees the circuit inputs are byte-for-byte
identical to the data committed in market_snapshot.prices_commitment.

If the ZK artifacts are absent (setup not yet run) or proof generation fails,
zk_proof is set to None and a warning is appended to the error bus — the order
is still emitted so the live pipeline is never blocked by the ZK layer.
"""

from __future__ import annotations

import logging
import time
import uuid

from .state import PipelineState
from ..privacy.witness_generator import generate_witness
from ..privacy.ezkl_manager import EzklManager

logger = logging.getLogger(__name__)

# Module-level singleton — reuses compiled artifacts across pipeline invocations.
# Instantiated lazily on first use so import cost is zero when ZK is not needed.
_ezkl_manager: EzklManager | None = None


def _get_ezkl_manager(bb_window: int, bb_std: float) -> EzklManager:
    global _ezkl_manager
    if _ezkl_manager is None or _ezkl_manager.window_size != bb_window:
        _ezkl_manager = EzklManager(window_size=bb_window, std_mult=bb_std)
    return _ezkl_manager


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
    price = state.get("current_price", 0.0)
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
    bb_std: float           = state.get("bb_std", 2.0)
    zk_window: list[float]  = all_prices[-bb_window:] if all_prices else []

    # ── Build the Witness (ZK public inputs) ─────────────────────────────
    confidence = bands["bandwidth"] if bands else 0.0
    witness = generate_witness(
        # Miner outputs — full price list for prices_commitment hash
        prices=all_prices,
        current_price=price,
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

    # ── Generate ZK proof ─────────────────────────────────────────────────
    # Passes zk_window (= prices[-bb_window:]) — the exact same slice that
    # Alpha_Agent fed to compute_bands().  EzklManager normalises internally
    # (÷ 1000) before the circuit, which is transparent to this caller.
    #
    # ZK is best-effort: missing artifacts (setup not yet run) or any
    # runtime error sets zk_proof to None without blocking order emission.
    zk_proof_hex: str | None = None
    if len(zk_window) >= bb_window:
        try:
            mgr        = _get_ezkl_manager(bb_window, bb_std)
            proof_path = mgr.gen_zk_proof(live_prices=zk_window)
            zk_proof_hex = proof_path.read_bytes().hex()
            logger.info(
                "orchestrator: ZK proof generated  size=%d bytes  witness_hash=%s",
                len(zk_proof_hex) // 2,
                witness["witness_hash"][:16] + "…",
            )
        except FileNotFoundError as exc:
            # ZK artifacts not set up yet — non-fatal
            errors.append(f"orchestrator: ZK artifacts missing ({exc}), proof skipped")
            logger.warning("orchestrator: ZK skipped — %s", exc)
        except Exception as exc:
            errors.append(f"orchestrator: ZK proof failed — {exc}")
            logger.exception("orchestrator: ZK proof generation error")
    else:
        errors.append(
            f"orchestrator: not enough prices for ZK proof "
            f"({len(zk_window)} < {bb_window}), proof skipped"
        )

    # ── Build the order ───────────────────────────────────────────────────
    order = {
        "order_id"    : str(uuid.uuid4()),
        "timestamp"   : int(time.time() * 1000),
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
        "zk_proof"    : zk_proof_hex,              # hex proof bytes, or None
        "meta": {
            "bb_upper"     : bands["upper"]  if bands else None,
            "bb_middle"    : bands["middle"] if bands else None,
            "bb_lower"     : bands["lower"]  if bands else None,
            "signal_reason": state.get("signal_reason", ""),
            "risk_reason"  : risk["reason"],
        },
    }

    return {"final_order": order, "witness": dict(witness), "errors": errors}
