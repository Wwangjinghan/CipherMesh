"""
Node: run_strategies
Converts raw MarketData snapshots into StrategySignals using pandas-ta.
"""

import pandas as pd
import pandas_ta as ta
from ..state import AgentState, MarketData, StrategySignal


def _to_df(ohlcv: list) -> pd.DataFrame:
    df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    return df.astype(float)


def _rsi_macd_signal(snapshot: MarketData) -> StrategySignal:
    """Simple RSI + MACD confluence strategy."""
    df = _to_df(snapshot["ohlcv"])
    df.ta.rsi(length=14, append=True)
    df.ta.macd(append=True)

    rsi_col = [c for c in df.columns if c.startswith("RSI_")]
    macd_col = [c for c in df.columns if c.startswith("MACD_")]
    signal_col = [c for c in df.columns if c.startswith("MACDs_")]

    if not rsi_col or not macd_col or not signal_col:
        return StrategySignal(
            strategy_name="rsi_macd",
            symbol=snapshot["symbol"],
            direction="neutral",
            strength=0.0,
            reason="insufficient data for indicators",
            metadata={},
        )

    rsi = df[rsi_col[0]].iloc[-1]
    macd = df[macd_col[0]].iloc[-1]
    macd_sig = df[signal_col[0]].iloc[-1]
    macd_cross = macd - macd_sig

    direction = "neutral"
    strength = 0.0

    if rsi < 35 and macd_cross > 0:
        direction = "long"
        strength = min(1.0, (35 - rsi) / 35 * 0.7 + abs(macd_cross) * 0.3)
    elif rsi > 65 and macd_cross < 0:
        direction = "short"
        strength = min(1.0, (rsi - 65) / 35 * 0.7 + abs(macd_cross) * 0.3)

    return StrategySignal(
        strategy_name="rsi_macd",
        symbol=snapshot["symbol"],
        direction=direction,
        strength=round(strength, 4),
        reason=f"RSI={rsi:.1f} MACD_cross={macd_cross:.6f}",
        metadata={"rsi": rsi, "macd": macd, "macd_signal": macd_sig},
    )


_STRATEGIES = [_rsi_macd_signal]


def run_strategies(state: AgentState) -> dict:
    signals: list[StrategySignal] = []
    errors: list[str] = []

    for snapshot in state.get("market_snapshots", []):
        if len(snapshot.get("ohlcv", [])) < 20:
            errors.append(f"strategy:{snapshot['symbol']} — fewer than 20 candles, skipping")
            continue
        for strategy_fn in _STRATEGIES:
            try:
                sig = strategy_fn(snapshot)
                signals.append(sig)
                # Attach computed indicators back onto the snapshot for downstream nodes
                snapshot["indicators"].update(sig["metadata"])
            except Exception as exc:
                errors.append(f"strategy:{snapshot['symbol']}:{strategy_fn.__name__} — {exc}")

    return {"signals": signals, "errors": errors}
