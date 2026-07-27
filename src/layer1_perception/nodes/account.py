"""
Node: fetch_account_state
Fetches balances and open positions from the primary exchange.
"""

import time
import ccxt
from ..state import AgentState, AccountState, Position, OpenOrder


def fetch_account_state(state: AgentState) -> dict:
    errors: list[str] = []
    exchanges = state.get("watch_exchanges", [])
    if not exchanges:
        return {"account": None, "errors": ["account: no exchanges configured"]}

    exchange_id = exchanges[0]
    try:
        # In production: inject authenticated client via config/secrets
        client: ccxt.Exchange = getattr(ccxt, exchange_id)({"enableRateLimit": True})
        balance = client.fetch_balance()
        positions_raw = client.fetch_positions() if hasattr(client, "fetch_positions") else []
        orders_raw = client.fetch_open_orders() if hasattr(client, "fetch_open_orders") else []

        quote = "USDT"
        total_equity = float(balance.get("total", {}).get(quote, 0.0))
        available = float(balance.get("free", {}).get(quote, 0.0))
        used = float(balance.get("used", {}).get(quote, 0.0))

        positions: list[Position] = [
            Position(
                symbol=p["symbol"],
                side=p["side"],
                size=float(p["contracts"] or 0),
                entry_price=float(p["entryPrice"] or 0),
                unrealized_pnl=float(p["unrealizedPnl"] or 0),
                leverage=float(p["leverage"] or 1),
            )
            for p in positions_raw
            if p.get("contracts")
        ]

        open_orders: list[OpenOrder] = [
            OpenOrder(
                order_id=o["id"],
                symbol=o["symbol"],
                side=o["side"],
                order_type=o["type"],
                price=o.get("price"),
                quantity=float(o["amount"]),
                filled=float(o.get("filled", 0)),
                status=o["status"],
            )
            for o in orders_raw
        ]

        account = AccountState(
            exchange=exchange_id,
            timestamp=int(time.time() * 1000),
            total_equity=total_equity,
            available_balance=available,
            used_margin=used,
            positions=positions,
            open_orders=open_orders,
            max_drawdown_pct=0.0,   # Computed by risk layer (Layer 2)
        )
        return {"account": account, "errors": errors}

    except Exception as exc:
        errors.append(f"account:{exchange_id} — {exc}")
        return {"account": None, "errors": errors}
