"""
Node: fetch_market_data
Pulls OHLCV + order-book snapshots from all configured exchanges via CCXT.
"""

import time
import ccxt
from ..state import AgentState, MarketData, OHLCV, OrderBookLevel


def _exchange_client(exchange_id: str) -> ccxt.Exchange:
    cls = getattr(ccxt, exchange_id)
    return cls({"enableRateLimit": True})


def _fetch_symbol(exchange: ccxt.Exchange, symbol: str) -> MarketData:
    ticker = exchange.fetch_ticker(symbol)
    raw_ohlcv = exchange.fetch_ohlcv(symbol, timeframe="1m", limit=50)
    ob = exchange.fetch_order_book(symbol, limit=5)

    ohlcv: list[OHLCV] = [
        {"timestamp": c[0], "open": c[1], "high": c[2], "low": c[3], "close": c[4], "volume": c[5]}
        for c in raw_ohlcv
    ]
    bids: list[OrderBookLevel] = [{"price": b[0], "size": b[1]} for b in ob["bids"]]
    asks: list[OrderBookLevel] = [{"price": a[0], "size": a[1]} for a in ob["asks"]]

    return MarketData(
        exchange=exchange.id,
        symbol=symbol,
        timestamp=int(time.time() * 1000),
        last_price=ticker["last"],
        bid=ticker["bid"],
        ask=ticker["ask"],
        volume_24h=ticker.get("quoteVolume", 0.0),
        ohlcv=ohlcv,
        bids=bids,
        asks=asks,
        indicators={},
    )


def fetch_market_data(state: AgentState) -> dict:
    snapshots: list[MarketData] = []
    errors: list[str] = []

    for exchange_id in state.get("watch_exchanges", []):
        try:
            client = _exchange_client(exchange_id)
            for symbol in state.get("watch_symbols", []):
                try:
                    snapshots.append(_fetch_symbol(client, symbol))
                except Exception as exc:
                    errors.append(f"market_data:{exchange_id}:{symbol} — {exc}")
        except Exception as exc:
            errors.append(f"market_data:init:{exchange_id} — {exc}")

    return {"market_snapshots": snapshots, "errors": errors}
