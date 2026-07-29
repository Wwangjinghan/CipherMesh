"""
Legacy-compatible CLI for the Bollinger pipeline.

The recommended persistent HITL entry point is
``src.agent_runtime.DynamicAgentRuntime``.  The phase-4
``src.agent_protocol.run_fixed_collaboration`` path and this CLI remain
compatibility adapters during migration.

Usage
-----
  python run_agents.py                              # default BTC/USDT, $10 000 equity
  python run_agents.py --symbol ETH/USDT --equity 25000
  python run_agents.py --layer2-url http://localhost:8000
  python run_agents.py --no-dispatch                # print only, skip Layer-2 POST
"""

from __future__ import annotations

import argparse
import asyncio
import json

import httpx

from src.agents import run_pipeline


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="CipherMesh Layer-1 BB pipeline")
    p.add_argument("--symbol",      default="BTC/USDT")
    p.add_argument("--exchange",    default="binance")
    p.add_argument("--equity",      type=float, default=10_000.0)
    p.add_argument("--risk-cap",    type=float, default=0.10)
    p.add_argument("--bb-window",   type=int,   default=20)
    p.add_argument("--bb-std",      type=float, default=2.0)
    p.add_argument(
        "--layer2-url",
        default="http://localhost:8000",
        help="Layer-2 gateway base URL (default: http://localhost:8000)",
    )
    p.add_argument(
        "--no-dispatch",
        action="store_true",
        help="Print JSON only; do not POST intent to Layer 2",
    )
    return p.parse_args()


async def _dispatch_intent(order: dict, layer2_url: str) -> dict:
    """
    Asynchronously POST the final order as an Intent to Layer-2 /submit_intent.

    Maps Layer-1 order fields → Intent fields:
      symbol / action → agent_id / side
      quantity        → amount
      entry_price     → limit_price
      witness_hash    → witness_hash  (ZK integrity chain preserved)
      proof_receipt   → provider-neutral proof binding
    """
    payload = {
        "agent_id":    order.get("symbol", "layer1_agent"),
        "symbol":      order.get("symbol", "UNKNOWN"),
        "side":        order["action"],
        "amount":      order["quantity"],
        "limit_price": order["entry_price"],
        "witness_hash": order["witness_hash"],
        "task_id": order["task_id"],
        "trace_id": order["trace_id"],
        "order_id": order["order_id"],
        "nonce": order["nonce"],
        "model_version": order["model_version"],
        "circuit_version": order["circuit_version"],
        "proof_expires_at": order["proof_expires_at"],
        "public_inputs": order["public_inputs"],
        "proof_receipt": order["proof_receipt"],
        "timestamp": order["timestamp"],
        "schema_version": order["schema_version"],
    }
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.post(f"{layer2_url}/submit_intent", json=payload)
        resp.raise_for_status()
        return resp.json()


async def main() -> None:
    args = _parse_args()

    print(f"\n{'='*60}")
    print(f"  CipherMesh  |  BB Pipeline  |  {args.symbol}")
    print(f"{'='*60}\n")

    state = run_pipeline(
        symbol=args.symbol,
        exchange=args.exchange,
        total_equity=args.equity,
        risk_cap=args.risk_cap,
        bb_window=args.bb_window,
        bb_std=args.bb_std,
    )

    # ── Miner summary ──────────────────────────────────────────────────────
    print("[Miner_Agent]")
    print(f"  current_price : {state['current_price']}")
    print(f"  prices fetched: {len(state['prices'])} candles")

    # ── Alpha summary ──────────────────────────────────────────────────────
    print("\n[Alpha_Agent]")
    if state["bands"]:
        b = state["bands"]
        print(f"  BB upper  : {b['upper']}")
        print(f"  BB middle : {b['middle']}")
        print(f"  BB lower  : {b['lower']}")
        print(f"  bandwidth : {b['bandwidth']:.4%}")
    print(f"  signal    : {state['signal']}")
    print(f"  reason    : {state['signal_reason']}")

    # ── Risk summary ───────────────────────────────────────────────────────
    print("\n[Risk_Agent]")
    if state["risk"]:
        r = state["risk"]
        print(f"  approved   : {r['approved']}")
        print(f"  qty        : {r['position_size']}")
        print(f"  notional   : {r['proposed_notional']} USDT")
        print(f"  stop_loss  : {r['stop_loss']}")
        print(f"  take_profit: {r['take_profit']}")
        print(f"  verdict    : {r['reason']}")

    # ── Final order ────────────────────────────────────────────────────────
    print("\n[Orchestrator]")
    if state["final_order"]:
        print("  ORDER APPROVED")
        print(json.dumps(state["final_order"], indent=4))
    else:
        print("  No order generated (HOLD or risk rejected)")

    # ── Witness (ZK public inputs) ─────────────────────────────────────────
    print("\n[Witness  —  ZK Public Inputs]")
    if state.get("witness"):
        w  = state["witness"]
        ms = w["market_snapshot"]
        rp = w["risk_params"]
        ds = w["decision_summary"]
        print(f"  witness_version       : {w['witness_version']}")
        print(f"  created_at            : {w['created_at']}")
        print()
        print(f"  [market_snapshot]")
        print(f"    symbol              : {ms['symbol']}")
        print(f"    current_price       : {ms['current_price']}")
        print(f"    prices_commitment   : {ms['prices_commitment']}")
        print(f"    prices_count        : {ms['prices_count']}")
        print(f"    bb_upper/mid/lower  : {ms['bb_upper']} / {ms['bb_middle']} / {ms['bb_lower']}")
        print(f"    bb_bandwidth        : {ms['bb_bandwidth']:.6f}")
        print(f"    signal              : {ms['signal']}")
        print()
        print(f"  [risk_params]")
        print(f"    total_equity        : {rp['total_equity']}")
        print(f"    risk_cap            : {rp['risk_cap']:.0%}")
        print(f"    max_allowed_notional: {rp['max_allowed_notional']}")
        print(f"    stop_loss_pct       : {rp['stop_loss_pct']:.0%}")
        print(f"    take_profit_pct     : {rp['take_profit_pct']:.0%}")
        print()
        print(f"  [decision_summary]")
        print(f"    action              : {ds['action']}")
        print(f"    quantity            : {ds['quantity']}")
        print(f"    entry_price         : {ds['entry_price']}")
        print(f"    stop_loss           : {ds['stop_loss']}")
        print(f"    take_profit         : {ds['take_profit']}")
        print(f"    notional            : {ds['notional']}")
        print()
        print(f"  decision_hash         : {w['decision_hash']}")
        print(f"  witness_hash          : {w['witness_hash']}")

        from src.privacy.witness_generator import witness_to_field_elements
        fe = witness_to_field_elements(w)
        print(f"\n  [field_elements]  ({len(fe)} elements, BN-254 compatible)")
        for i, v in enumerate(fe):
            print(f"    [{i:02d}] {v}")
    else:
        print("  No witness generated")

    # ── Errors ─────────────────────────────────────────────────────────────
    if state["errors"]:
        print("\n[Errors / Warnings]")
        for e in state["errors"]:
            print(f"  ! {e}")

    # ── Layer-2 dispatch ───────────────────────────────────────────────────
    if state["final_order"] and not args.no_dispatch:
        order = state["final_order"]
        print(f"\n[Layer 2 Dispatch  →  {args.layer2_url}]")
        try:
            result = await _dispatch_intent(order, args.layer2_url)
            print(f"  queued     : {result.get('queued')}")
            print(f"  queue_size : {result.get('queue_size')}")
            print(f"  agent_id   : {result.get('agent_id')}")
            print(f"  side       : {result.get('side')}")
            print(f"  amount     : {result.get('amount')}")
            print(f"  limit_price: {result.get('limit_price')}")
        except httpx.ConnectError:
            print(f"  Layer 2 not reachable at {args.layer2_url}")
            print("  (start with: uvicorn src.layer2_cow.app:app --reload)")
        except httpx.HTTPStatusError as exc:
            print(f"  HTTP {exc.response.status_code}: {exc.response.text}")
        except Exception as exc:
            print(f"  dispatch error: {exc}")
    elif state["final_order"] and args.no_dispatch:
        print("\n[Layer 2 Dispatch]  skipped (--no-dispatch)")

    print(f"\n{'='*60}\n")


if __name__ == "__main__":
    asyncio.run(main())
