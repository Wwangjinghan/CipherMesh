"""
CipherMesh Layer 2 — CoW Matching Engine
==========================================
Coincidence-of-Wants batch auction kernel.

Algorithm (per batch):
  1. Partition PENDING orders for the symbol into buys (desc by price)
     and sells (asc by price).
  2. Walk the sorted lists: wherever buy.limit_price >= sell.limit_price
     a match exists.  Clearing price = midpoint of the two limit prices.
  3. Fill quantity = min(buy.remaining_qty, sell.remaining_qty).
  4. Advance the exhausted side's pointer; repeat until no overlap.
  5. Emit MatchedPair + FillReceipt for each fill; mark orders MATCHED/PARTIAL.

CoW surplus = amount each side saves vs. its stated limit price.
A buy at 65 000 paired with a sell at 63 000 clears at 64 000:
  buyer  saves  1 000 / unit
  seller gains    1 000 / unit above their floor

polars is imported for the order_book_df() diagnostic helper which
renders the live queue as a columnar DataFrame — useful for monitoring
and future vectorised matching at scale.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

import polars as pl

from .models import (
    Batch,
    FillReceipt,
    InboundOrder,
    Intent,
    MatchedPair,
    MatchResult,
    NetExposure,
    OrderSide,
    OrderStatus,
    Settlement,
)

logger = logging.getLogger(__name__)

_EPSILON = 1e-10


class CowEngine:
    def __init__(self) -> None:
        self._orders: dict[str, InboundOrder] = {}              # order_id → order
        self._queues: dict[str, list[str]] = defaultdict(list)   # symbol → [order_ids]
        self._batch_counter: dict[str, int] = defaultdict(int)
        self._receipts: list[FillReceipt] = []
        self._lock = asyncio.Lock()

    # ── public API ────────────────────────────────────────────────────────────

    async def submit(self, order: InboundOrder) -> str:
        """Queue an order for the next CoW batch. Returns the order_id."""
        async with self._lock:
            order.remaining_qty = order.quantity
            order.filled_qty = 0.0
            order.status = OrderStatus.PENDING
            self._orders[order.order_id] = order
            self._queues[order.symbol].append(order.order_id)
        logger.info(
            "submit order_id=%s side=%s symbol=%s price=%.4f qty=%.6f",
            order.order_id, order.side, order.symbol, order.limit_price, order.quantity,
        )
        return order.order_id

    async def run_batch(self, symbol: str) -> Settlement:
        """Execute one CoW settlement round for *symbol*. Thread-safe."""
        async with self._lock:
            return self._settle(symbol)

    def get_order(self, order_id: str) -> Optional[InboundOrder]:
        return self._orders.get(order_id)

    def pending_count(self, symbol: str) -> int:
        return sum(
            1 for oid in self._queues.get(symbol, [])
            if self._orders[oid].status == OrderStatus.PENDING
        )

    def receipts_for(self, order_id: str) -> list[FillReceipt]:
        return [r for r in self._receipts if r.order_id == order_id]

    def order_book_df(self, symbol: str) -> pl.DataFrame:
        """
        Returns the live pending order book for *symbol* as a polars DataFrame.
        Columns: order_id, side, limit_price, remaining_qty, submitted_at.
        Useful for monitoring and future vectorised matching.
        """
        rows = [
            {
                "order_id":      oid,
                "side":          self._orders[oid].side.value,
                "limit_price":   self._orders[oid].limit_price,
                "remaining_qty": self._orders[oid].remaining_qty,
                "submitted_at":  self._orders[oid].submitted_at,
            }
            for oid in self._queues.get(symbol, [])
            if self._orders[oid].status == OrderStatus.PENDING
        ]
        if not rows:
            return pl.DataFrame(
                schema={
                    "order_id":      pl.Utf8,
                    "side":          pl.Utf8,
                    "limit_price":   pl.Float64,
                    "remaining_qty": pl.Float64,
                    "submitted_at":  pl.Int64,
                }
            )
        return pl.DataFrame(rows)

    # ── internal matching ─────────────────────────────────────────────────────

    def _settle(self, symbol: str) -> Settlement:
        batch_num = self._batch_counter[symbol] + 1
        self._batch_counter[symbol] = batch_num

        pending = [
            self._orders[oid]
            for oid in self._queues.get(symbol, [])
            if self._orders[oid].status == OrderStatus.PENDING
        ]

        buys = sorted(
            [o for o in pending if o.side == OrderSide.BUY],
            key=lambda o: o.limit_price,
            reverse=True,
        )
        sells = sorted(
            [o for o in pending if o.side == OrderSide.SELL],
            key=lambda o: o.limit_price,
        )

        matches: list[MatchedPair] = []
        new_receipts: list[FillReceipt] = []

        bi, si = 0, 0
        while bi < len(buys) and si < len(sells):
            buy = buys[bi]
            sell = sells[si]

            if buy.limit_price < sell.limit_price:
                break  # no overlap; remaining pairs cannot match

            clearing  = round((buy.limit_price + sell.limit_price) / 2, 8)
            fill_qty  = round(min(buy.remaining_qty, sell.remaining_qty), 8)
            notional  = round(clearing * fill_qty, 6)

            buy_surplus_total  = round((buy.limit_price  - clearing) * fill_qty, 6)
            sell_surplus_total = round((clearing - sell.limit_price) * fill_qty, 6)

            pair = MatchedPair(
                buy_order_id=buy.order_id,
                sell_order_id=sell.order_id,
                symbol=symbol,
                clearing_price=clearing,
                fill_quantity=fill_qty,
                notional_value=notional,
                buy_surplus=buy_surplus_total,
                sell_surplus=sell_surplus_total,
                buy_witness_hash=buy.witness_hash,
                sell_witness_hash=sell.witness_hash,
            )
            matches.append(pair)

            for order, surplus_total in [(buy, buy_surplus_total), (sell, sell_surplus_total)]:
                order.filled_qty    = round(order.filled_qty + fill_qty, 8)
                order.remaining_qty = round(order.remaining_qty - fill_qty, 8)
                order.status = (
                    OrderStatus.MATCHED if order.remaining_qty < 1e-10
                    else OrderStatus.PARTIAL
                )
                surplus_per_unit = round(surplus_total / fill_qty, 8) if fill_qty else 0.0
                new_receipts.append(FillReceipt(
                    order_id=order.order_id,
                    match_id=pair.match_id,
                    settlement_id="",        # back-filled below
                    symbol=symbol,
                    side=order.side,
                    fill_price=clearing,
                    fill_quantity=fill_qty,
                    surplus_per_unit=surplus_per_unit,
                    total_surplus=surplus_total,
                    witness_hash=order.witness_hash,
                ))

            if buy.remaining_qty < 1e-10:
                bi += 1
            if sell.remaining_qty < 1e-10:
                si += 1

        unmatched_buys  = [o.order_id for o in buys[bi:]  if o.status == OrderStatus.PENDING]
        unmatched_sells = [o.order_id for o in sells[si:] if o.status == OrderStatus.PENDING]

        settlement = Settlement(
            batch_number=batch_num,
            symbol=symbol,
            matches=matches,
            unmatched_buy_ids=unmatched_buys,
            unmatched_sell_ids=unmatched_sells,
            total_volume=round(sum(m.notional_value for m in matches), 2),
            total_matches=len(matches),
        )

        for r in new_receipts:
            r.settlement_id = settlement.settlement_id
        self._receipts.extend(new_receipts)

        logger.info(
            "batch=%d symbol=%s matches=%d volume=%.2f "
            "unmatched_buys=%d unmatched_sells=%d",
            batch_num, symbol, len(matches), settlement.total_volume,
            len(unmatched_buys), len(unmatched_sells),
        )
        return settlement


# ── BatchAuctionEngine ────────────────────────────────────────────────────────

@dataclass
class IntentFill:
    """Per-intent fill result produced by BatchAuctionEngine."""

    agent_id: str
    witness_hash: str
    side: OrderSide
    original_amount: float
    filled_amount: float        # matched internally; 0.0 if no fill
    remaining_amount: float     # left unmatched after the batch
    fill_price: float           # clearing price; 0.0 if unfilled
    is_fully_filled: bool


@dataclass
class BatchResult:
    """Complete output of one BatchAuctionEngine.run_batch() call."""

    batch_id: str
    clearing_price: float
    matched_volume: float
    fills: list[IntentFill]
    match_result: MatchResult


class BatchAuctionEngine:
    """
    Call-auction (single-price batch auction) engine.

    Distinct from CowEngine (greedy pairwise, per-pair midpoint prices).
    BatchAuctionEngine finds ONE equilibrium clearing price P* for the whole
    batch — the price that maximises total traded volume across all intents.

    Algorithm
    ---------
    1. intents_to_df()       — materialise Intents as a typed polars DataFrame.
    2. _build_curves()       — evaluate demand(P) and supply(P) at every
                               candidate price (union of all limit prices).
                               demand(P) = Σ buy amounts where limit_price ≥ P
                               supply(P) = Σ sell amounts where limit_price ≤ P
    3. _find_clearing_price() — P* = midpoint of the volume-maximising range;
                               volume(P) = min(demand(P), supply(P)).
    4. _allocate_fills()     — pro-rata fill assignment at P*; the
                               supply-constrained side fills 100 %, the other
                               side fills proportionally.
    5. _net_exposure()       — residual unmatched buy − sell volume → NetExposure
                               for Layer-3 external routing.
    """

    def __init__(self) -> None:
        self._batch_counter: int = 0

    # ── public API ────────────────────────────────────────────────────────────

    def intents_to_df(self, intents: list[Intent]) -> pl.DataFrame:
        """Convert a list of Intent objects to a typed polars DataFrame."""
        _SCHEMA = {
            "agent_id":    pl.Utf8,
            "side":        pl.Utf8,
            "amount":      pl.Float64,
            "limit_price": pl.Float64,
            "witness_hash": pl.Utf8,
            "timestamp":   pl.Int64,
        }
        if not intents:
            return pl.DataFrame(schema=_SCHEMA)
        return pl.DataFrame(
            [
                {
                    "agent_id":    i.agent_id,
                    "side":        i.side.value,
                    "amount":      i.amount,
                    "limit_price": i.limit_price,
                    "witness_hash": i.witness_hash,
                    "timestamp":   i.timestamp,
                }
                for i in intents
            ],
            schema=_SCHEMA,
        )

    def calculate_clearing_price(
        self,
        intents: list[Intent],
    ) -> tuple[float, MatchResult]:
        """
        Find the equilibrium clearing price and return a MatchResult.

        1. Separate buys / sells into polars DataFrames.
        2. Build supply and demand curves at every candidate price level.
        3. P* = midpoint of the volume-maximising range in the curve.
        4. Compute NetExposure from residual unmatched volumes.
        """
        df = self.intents_to_df(intents)

        if df.is_empty():
            return 0.0, MatchResult(
                matched_volume=0.0,
                clearing_price=0.0,
                net_exposure=NetExposure(side=None, amount=0.0),
            )

        buys_df  = df.filter(pl.col("side") == "BUY")
        sells_df = df.filter(pl.col("side") == "SELL")

        total_buy  = float(buys_df["amount"].sum()  if not buys_df.is_empty()  else 0.0)
        total_sell = float(sells_df["amount"].sum() if not sells_df.is_empty() else 0.0)

        # edge case: only one side present
        if buys_df.is_empty() or sells_df.is_empty():
            return 0.0, MatchResult(
                matched_volume=0.0,
                clearing_price=0.0,
                net_exposure=self._net_exposure(total_buy, total_sell),
            )

        candidates = sorted(set(df["limit_price"].to_list()))
        curve_df   = self._build_curves(buys_df, sells_df, candidates)
        clearing_price, matched_volume = self._find_clearing_price(curve_df)

        if clearing_price <= 0.0 or matched_volume < _EPSILON:
            # buy/sell ranges do not overlap
            return 0.0, MatchResult(
                matched_volume=0.0,
                clearing_price=0.0,
                net_exposure=self._net_exposure(total_buy, total_sell),
            )

        return clearing_price, MatchResult(
            matched_volume=round(matched_volume, 8),
            clearing_price=clearing_price,
            net_exposure=self._net_exposure(
                total_buy  - matched_volume,
                total_sell - matched_volume,
            ),
        )

    def run_batch(self, batch: Batch) -> BatchResult:
        """
        Process a Batch end-to-end.
        Calls calculate_clearing_price(), allocates per-intent fills,
        and returns a BatchResult containing fills and MatchResult.
        """
        self._batch_counter += 1
        clearing_price, match_result = self.calculate_clearing_price(batch.intents)
        fills = self._allocate_fills(
            batch.intents, clearing_price, match_result.matched_volume
        )

        logger.info(
            "batch_id=%s clearing_price=%.4f matched_volume=%.6f "
            "net_side=%s net_amount=%.6f intents=%d",
            batch.batch_id, clearing_price, match_result.matched_volume,
            match_result.net_exposure.side,
            match_result.net_exposure.amount,
            len(batch.intents),
        )

        return BatchResult(
            batch_id=batch.batch_id,
            clearing_price=clearing_price,
            matched_volume=match_result.matched_volume,
            fills=fills,
            match_result=match_result,
        )

    # ── internal helpers ──────────────────────────────────────────────────────

    def _build_curves(
        self,
        buys_df: pl.DataFrame,
        sells_df: pl.DataFrame,
        candidate_prices: list[float],
    ) -> pl.DataFrame:
        """
        Evaluate demand, supply, and tradeable volume at each candidate price.

        demand(P) = Σ buy amounts  where limit_price ≥ P   (buyer accepts P)
        supply(P) = Σ sell amounts where limit_price ≤ P   (seller accepts P)
        volume(P) = min(demand(P), supply(P))
        """
        rows = [
            {
                "price":  p,
                "demand": float(
                    buys_df.filter(pl.col("limit_price") >= p)["amount"].sum() or 0.0
                ),
                "supply": float(
                    sells_df.filter(pl.col("limit_price") <= p)["amount"].sum() or 0.0
                ),
            }
            for p in candidate_prices
        ]
        return (
            pl.DataFrame(rows)
            .with_columns(
                pl.min_horizontal(pl.col("demand"), pl.col("supply")).alias("volume")
            )
        )

    @staticmethod
    def _find_clearing_price(curve_df: pl.DataFrame) -> tuple[float, float]:
        """
        Return (clearing_price, matched_volume).

        P* = midpoint of the price range where volume is maximised.
        Returns (0.0, 0.0) when buy and sell ranges do not overlap.
        """
        max_vol = float(curve_df["volume"].max() or 0.0)
        if max_vol < _EPSILON:
            return 0.0, 0.0

        best    = curve_df.filter(pl.col("volume") == max_vol)
        p_low   = float(best["price"].min())
        p_high  = float(best["price"].max())
        return round((p_low + p_high) / 2, 8), max_vol

    @staticmethod
    def _allocate_fills(
        intents: list[Intent],
        clearing_price: float,
        matched_volume: float,
    ) -> list[IntentFill]:
        """
        Distribute matched_volume among eligible intents at clearing_price.

        Eligible buyers:  limit_price >= clearing_price
        Eligible sellers: limit_price <= clearing_price
        Ineligible intents receive zero fill.

        The supply-constrained side fills completely; the other side is
        filled pro-rata (proportional to each intent's amount share).
        """
        if clearing_price <= 0.0 or matched_volume < _EPSILON:
            return [
                IntentFill(
                    agent_id=i.agent_id, witness_hash=i.witness_hash,
                    side=i.side, original_amount=i.amount,
                    filled_amount=0.0, remaining_amount=i.amount,
                    fill_price=0.0, is_fully_filled=False,
                )
                for i in intents
            ]

        el_buys  = [i for i in intents
                    if i.side == OrderSide.BUY  and i.limit_price >= clearing_price]
        el_sells = [i for i in intents
                    if i.side == OrderSide.SELL and i.limit_price <= clearing_price]
        skipped  = [i for i in intents if i not in el_buys and i not in el_sells]

        total_el_buy  = sum(i.amount for i in el_buys)
        total_el_sell = sum(i.amount for i in el_sells)

        def _pro_rata(group: list[Intent], available: float) -> list[IntentFill]:
            total = sum(i.amount for i in group)
            result: list[IntentFill] = []
            for intent in group:
                if total < _EPSILON:
                    fill = 0.0
                elif available >= total - _EPSILON:
                    fill = intent.amount             # fully covered
                else:
                    fill = round(intent.amount * available / total, 8)
                result.append(IntentFill(
                    agent_id=intent.agent_id,
                    witness_hash=intent.witness_hash,
                    side=intent.side,
                    original_amount=intent.amount,
                    filled_amount=fill,
                    remaining_amount=round(intent.amount - fill, 8),
                    fill_price=clearing_price,
                    is_fully_filled=abs(fill - intent.amount) < _EPSILON,
                ))
            return result

        # supply-constrained → sellers fill 100 %, buyers pro-rata (and vice-versa)
        if total_el_buy <= total_el_sell:
            buy_fills  = _pro_rata(el_buys,  total_el_buy)   # demand is the limit
            sell_fills = _pro_rata(el_sells, matched_volume)
        else:
            buy_fills  = _pro_rata(el_buys,  matched_volume)
            sell_fills = _pro_rata(el_sells, total_el_sell)   # supply is the limit

        return buy_fills + sell_fills + [
            IntentFill(
                agent_id=i.agent_id, witness_hash=i.witness_hash,
                side=i.side, original_amount=i.amount,
                filled_amount=0.0, remaining_amount=i.amount,
                fill_price=0.0, is_fully_filled=False,
            )
            for i in skipped
        ]

    @staticmethod
    def _net_exposure(unfilled_buy: float, unfilled_sell: float) -> NetExposure:
        """Convert residual buy/sell volumes into a signed NetExposure."""
        diff = unfilled_buy - unfilled_sell
        if diff > _EPSILON:
            return NetExposure(side=OrderSide.BUY,  amount=round(diff, 8))
        if diff < -_EPSILON:
            return NetExposure(side=OrderSide.SELL, amount=round(-diff, 8))
        return NetExposure(side=None, amount=0.0)
