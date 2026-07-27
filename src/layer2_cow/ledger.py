"""
CipherMesh Layer 2 — Internal Ledger
======================================
Double-entry in-memory ledger that tracks balances, net positions,
realised PnL, and an immutable audit log across all CoW settlements.

Persistence
───────────
apply_settlement()     — synchronous in-memory update (unchanged public API).
persist_settlement()   — async counterpart: writes Settlement header +
                         per-fill AuditRows to SQLite via SQLAlchemy async.
rehydrate_ledger()     — reads every AuditRow from the DB and replays each
                         fill into a fresh LedgerState, restoring full
                         in-memory state after a process restart.

Call order in app.py lifespan:
  1. await init_db()                  — create tables if absent
  2. await rehydrate_ledger(ledger)   — restore in-memory state from DB
  3. ... normal operation ...
  4. In every apply_settlement() call site: also await persist_settlement()

polars is used by audit_df() to materialise the audit log as a typed
DataFrame for slicing, aggregation, and export.
scipy.stats is used by pnl_stats() to compute distributional metrics
(mean, std, skew) over an account's trade-level PnL — useful for
risk reporting and Layer-3 ZK circuit inputs.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from typing import Optional

import polars as pl
from scipy import stats as sp_stats
from sqlalchemy import select

from .db import AuditRow, SettlementRow, get_session
from .models import Settlement

logger = logging.getLogger(__name__)


class LedgerState:
    def __init__(self) -> None:
        # balances[account][asset] = float
        self._balances: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        # positions[account][symbol] = signed net qty (positive = long)
        self._positions: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        # realised_pnl[account][symbol]
        self._realised_pnl: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        # per-trade PnL for statistical analysis: account → list[float]
        self._trade_pnl: dict[str, list[float]] = defaultdict(list)
        # flat audit log rows
        self._audit_log: list[dict] = []
        # settled settlement IDs (deduplicate re-application)
        self._applied: set[str] = set()

    # ── balance management ────────────────────────────────────────────────────

    def deposit(self, account: str, asset: str, amount: float) -> None:
        if amount <= 0:
            raise ValueError(f"deposit amount must be positive, got {amount}")
        self._balances[account][asset] += amount
        logger.debug("deposit account=%s asset=%s amount=%.6f", account, asset, amount)

    def withdraw(self, account: str, asset: str, amount: float) -> None:
        if amount <= 0:
            raise ValueError(f"withdraw amount must be positive, got {amount}")
        bal = self._balances[account][asset]
        if bal < amount:
            raise ValueError(
                f"insufficient balance: account={account} asset={asset} "
                f"have={bal:.6f} need={amount:.6f}"
            )
        self._balances[account][asset] -= amount
        logger.debug("withdraw account=%s asset=%s amount=%.6f", account, asset, amount)

    def get_balance(self, account: str, asset: str) -> float:
        return self._balances[account][asset]

    # ── position queries ──────────────────────────────────────────────────────

    def get_position(self, account: str, symbol: str) -> float:
        """Signed net quantity: positive = long, negative = short."""
        return self._positions[account][symbol]

    def get_realised_pnl(self, account: str, symbol: str) -> float:
        return self._realised_pnl[account][symbol]

    # ── settlement application ────────────────────────────────────────────────

    def apply_settlement(
        self,
        settlement: Settlement,
        order_account_map: dict[str, str],
    ) -> None:
        """
        Apply all fills from *settlement* to the affected accounts.

        order_account_map maps order_id → account_id.  Orders not in the
        map are treated as counterparties outside this ledger and are
        silently skipped.

        Idempotent: re-applying the same settlement_id is a no-op.
        """
        if settlement.settlement_id in self._applied:
            logger.warning("skip duplicate settlement sid=%s", settlement.settlement_id)
            return

        for pair in settlement.matches:
            symbol = pair.symbol
            base, quote = symbol.split("/")
            price    = pair.clearing_price
            qty      = pair.fill_quantity
            notional = pair.notional_value
            ts       = pair.matched_at

            sides = [
                (pair.buy_order_id,  "BUY",  pair.buy_surplus),
                (pair.sell_order_id, "SELL", pair.sell_surplus),
            ]
            for order_id, side_name, surplus in sides:
                account = order_account_map.get(order_id)
                if account is None:
                    continue

                if side_name == "BUY":
                    self._balances[account][quote] -= notional
                    self._balances[account][base]  += qty
                    self._positions[account][symbol] += qty
                else:
                    self._balances[account][base]  -= qty
                    self._balances[account][quote] += notional
                    self._positions[account][symbol] -= qty

                # surplus = CoW benefit per fill (always ≥ 0)
                self._realised_pnl[account][symbol] += surplus
                self._trade_pnl[account].append(surplus)

                self._audit_log.append({
                    "ts_ms":         ts,
                    "settlement_id": settlement.settlement_id,
                    "match_id":      pair.match_id,
                    "account":       account,
                    "symbol":        symbol,
                    "side":          side_name,
                    "price":         price,
                    "quantity":      qty,
                    "notional":      notional,
                    "surplus":       surplus,
                })

        self._applied.add(settlement.settlement_id)
        logger.info(
            "apply_settlement sid=%s matches=%d",
            settlement.settlement_id, len(settlement.matches),
        )

    # ── analytics ─────────────────────────────────────────────────────────────

    def audit_df(self, account: Optional[str] = None) -> pl.DataFrame:
        """
        Materialise the audit log as a polars DataFrame.
        Optionally filter by account.
        """
        rows = (
            self._audit_log if account is None
            else [r for r in self._audit_log if r["account"] == account]
        )
        if not rows:
            return pl.DataFrame(
                schema={
                    "ts_ms": pl.Int64, "settlement_id": pl.Utf8,
                    "match_id": pl.Utf8, "account": pl.Utf8,
                    "symbol": pl.Utf8, "side": pl.Utf8,
                    "price": pl.Float64, "quantity": pl.Float64,
                    "notional": pl.Float64, "surplus": pl.Float64,
                }
            )
        return pl.DataFrame(rows)

    def pnl_stats(self, account: str) -> dict:
        """
        Distributional statistics over per-trade CoW surplus for *account*.
        Uses scipy.stats for skewness — useful for ZK circuit risk inputs.
        Returns zeros when the account has no trades.
        """
        trades = self._trade_pnl.get(account, [])
        if not trades:
            return {"count": 0, "mean": 0.0, "std": 0.0, "skew": 0.0, "total": 0.0}

        arr = trades  # list[float]
        desc = sp_stats.describe(arr)
        return {
            "count": desc.nobs,
            "mean":  round(desc.mean, 8),
            "std":   round(desc.variance ** 0.5, 8),
            "skew":  round(sp_stats.skew(arr), 8),
            "total": round(sum(arr), 8),
        }

    def snapshot(self) -> dict:
        """Full ledger snapshot for debugging / persistence handoff."""
        return {
            "ts_ms":             int(time.time() * 1000),
            "balances":          {k: dict(v) for k, v in self._balances.items()},
            "positions":         {k: dict(v) for k, v in self._positions.items()},
            "realised_pnl":      {k: dict(v) for k, v in self._realised_pnl.items()},
            "settlements_count": len(self._applied),
            "audit_log_entries": len(self._audit_log),
        }


# ── Async persistence helpers ─────────────────────────────────────────────────

async def persist_settlement(
    settlement: Settlement,
    order_account_map: dict[str, str],
) -> None:
    """
    Write *settlement* to SQLite in a single transaction.

    Inserts:
      • One SettlementRow (header).
      • One AuditRow per (account × MatchedPair) fill, matching exactly
        the rows that LedgerState.apply_settlement() appends to _audit_log.

    This function is a pure DB write — it does NOT update the in-memory
    LedgerState.  Call apply_settlement() first, then persist_settlement().

    Idempotent: if the settlement_id already exists in the DB the entire
    call is a no-op (checked via a SELECT before the INSERT so that fill
    rows are never duplicated either).
    """
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    async with get_session() as session:
        async with session.begin():
            # ── Idempotency guard ─────────────────────────────────────
            existing = await session.get(SettlementRow, settlement.settlement_id)
            if existing is not None:
                logger.debug(
                    "persist_settlement: skip duplicate sid=%s",
                    settlement.settlement_id,
                )
                return

            # ── Settlement header ─────────────────────────────────────
            session.add(SettlementRow(
                settlement_id=settlement.settlement_id,
                batch_number=settlement.batch_number,
                symbol=settlement.symbol,
                total_volume=settlement.total_volume,
                total_matches=settlement.total_matches,
                settled_at=settlement.settled_at,
            ))

            # ── Per-fill audit rows ───────────────────────────────────
            for pair in settlement.matches:
                symbol   = pair.symbol
                price    = pair.clearing_price
                qty      = pair.fill_quantity
                notional = pair.notional_value
                ts       = pair.matched_at

                for order_id, side_name, surplus in [
                    (pair.buy_order_id,  "BUY",  pair.buy_surplus),
                    (pair.sell_order_id, "SELL", pair.sell_surplus),
                ]:
                    account = order_account_map.get(order_id)
                    if account is None:
                        continue
                    session.add(AuditRow(
                        ts_ms=ts,
                        settlement_id=settlement.settlement_id,
                        match_id=pair.match_id,
                        account=account,
                        symbol=symbol,
                        side=side_name,
                        price=price,
                        quantity=qty,
                        notional=notional,
                        surplus=surplus,
                    ))

    logger.info(
        "persist_settlement: sid=%s matches=%d",
        settlement.settlement_id, settlement.total_matches,
    )


async def rehydrate_ledger(ledger: LedgerState) -> None:
    """
    Replay every AuditRow from the DB into *ledger*, restoring the full
    in-memory state after a process restart.

    Algorithm
    ─────────
    Each AuditRow is a committed fill event.  We replay it directly into
    the LedgerState internals (balances, positions, realised_pnl,
    trade_pnl, audit_log, applied set) without going through
    apply_settlement(), because:

      • We don't have the original Settlement objects at rehydration time.
      • apply_settlement() is idempotent per settlement_id but expects the
        full Settlement model — reconstructing it from DB rows is fragile.

    Rows are processed in (ts_ms, id) order to preserve fill ordering.
    The _applied set is populated from the settlements table so that any
    new settlements arriving after rehydration are not double-written.
    """
    async with get_session() as session:
        # ── Mark all persisted settlement IDs as applied ──────────────
        srows = (
            await session.execute(select(SettlementRow))
        ).scalars().all()
        for s in srows:
            ledger._applied.add(s.settlement_id)

        # ── Replay fills in chronological order ───────────────────────
        arows = (
            await session.execute(
                select(AuditRow).order_by(AuditRow.ts_ms, AuditRow.id)
            )
        ).scalars().all()

    for row in arows:
        account = row.account
        symbol  = row.symbol
        base, quote = symbol.split("/")
        qty      = row.quantity
        notional = row.notional
        surplus  = row.surplus

        if row.side == "BUY":
            ledger._balances[account][quote] -= notional
            ledger._balances[account][base]  += qty
            ledger._positions[account][symbol] += qty
        else:
            ledger._balances[account][base]  -= qty
            ledger._balances[account][quote] += notional
            ledger._positions[account][symbol] -= qty

        ledger._realised_pnl[account][symbol] += surplus
        ledger._trade_pnl[account].append(surplus)
        ledger._audit_log.append({
            "ts_ms":         row.ts_ms,
            "settlement_id": row.settlement_id,
            "match_id":      row.match_id,
            "account":       account,
            "symbol":        symbol,
            "side":          row.side,
            "price":         row.price,
            "quantity":      qty,
            "notional":      notional,
            "surplus":       surplus,
        })

    logger.info(
        "rehydrate_ledger: restored %d settlements, %d fills",
        len(ledger._applied), len(arows),
    )
