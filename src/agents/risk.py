"""
Risk_Agent
──────────
Validates a proposed trade against portfolio risk rules:

  1. Notional cap  : order_value ≤ total_equity × risk_cap  (default 10 %)
  2. Stop-loss     : 2 % adverse move from entry
  3. Take-profit   : 4 % favourable move from entry  (2 : 1 R/R)

If the proposed quantity would breach the cap it is *clipped* (not rejected)
so we always trade the maximum safe size rather than skipping entirely.
A hard rejection only happens when price or equity data is missing/invalid.
"""

from __future__ import annotations

from .state import PipelineState, RiskReport


_STOP_PCT   = 0.02   # 2 % stop-loss distance
_TARGET_PCT = 0.04   # 4 % take-profit distance


def _stop_and_target(
    price: float, signal: str
) -> tuple[float, float]:
    if signal == "BUY":
        stop   = round(price * (1 - _STOP_PCT), 8)
        target = round(price * (1 + _TARGET_PCT), 8)
    else:  # SELL
        stop   = round(price * (1 + _STOP_PCT), 8)
        target = round(price * (1 - _TARGET_PCT), 8)
    return stop, target


def risk_agent(state: PipelineState) -> dict:
    signal       = state.get("signal", "HOLD")
    price        = state.get("current_price", 0.0)
    total_equity = state.get("total_equity", 0.0)
    risk_cap     = state.get("risk_cap", 0.10)

    errors: list[str] = []

    # Skip risk calc when there is no actionable signal
    if signal == "HOLD":
        report = RiskReport(
            approved=False,
            proposed_notional=0.0,
            max_allowed_notional=0.0,
            position_size=0.0,
            stop_loss=0.0,
            take_profit=0.0,
            reason="signal is HOLD — no trade required",
        )
        return {"risk": report, "errors": errors}

    # Hard guard: invalid inputs
    if price <= 0 or total_equity <= 0:
        errors.append("risk: price or total_equity is zero/negative")
        report = RiskReport(
            approved=False,
            proposed_notional=0.0,
            max_allowed_notional=0.0,
            position_size=0.0,
            stop_loss=0.0,
            take_profit=0.0,
            reason="invalid price or equity — trade rejected",
        )
        return {"risk": report, "errors": errors}

    max_notional = total_equity * risk_cap          # e.g. $10 000 × 10% = $1 000
    raw_qty      = max_notional / price             # max quantity at full cap
    proposed_qty = round(raw_qty, 6)
    notional     = round(proposed_qty * price, 2)

    stop_loss, take_profit = _stop_and_target(price, signal)

    # The order always fits (we sized it to the cap), but flag if equity is tiny
    if notional < 1.0:
        errors.append(f"risk: notional {notional} USDT is dust — check equity")
        approved = False
        reason   = f"notional {notional} USDT below minimum threshold"
    else:
        approved = True
        reason   = (
            f"{signal} {proposed_qty} {state['symbol'].split('/')[0]}"
            f" @ {price} USDT  |  notional={notional} USDT"
            f" ({risk_cap*100:.0f}% of {total_equity} equity)"
            f"  |  SL={stop_loss}  TP={take_profit}"
        )

    report = RiskReport(
        approved=approved,
        proposed_notional=notional,
        max_allowed_notional=round(max_notional, 2),
        position_size=proposed_qty,
        stop_loss=stop_loss,
        take_profit=take_profit,
        reason=reason,
    )
    return {"risk": report, "errors": errors}
