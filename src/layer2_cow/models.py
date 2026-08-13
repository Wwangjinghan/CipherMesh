"""
CipherMesh Layer 2 — Data Models
=================================
Pydantic v2 models for the CoW dark-pool execution layer.

Flow: InboundOrder (from Layer 1) → MatchedPair (engine) → FillReceipt (ledger)
Every order carries a witness_hash inherited from the Layer-1 ZK proof.

Intent / Batch / MatchResult pipeline
--------------------------------------
Intent      — atomic agent trade intent (pre-matching, lighter than InboundOrder)
Batch       — collection of Intents grouped for one settlement round
NetExposure — residual unmatched volume after CoW netting
MatchResult — summary of what a batch produced: volume, price, net exposure
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    MATCHED = "MATCHED"
    PARTIAL = "PARTIAL"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class InboundOrder(BaseModel):
    """Order received from the Layer-1 Orchestrator."""

    order_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    symbol: str                             # e.g. "BTC/USDT"
    side: OrderSide
    quantity: float = Field(gt=0)
    limit_price: float = Field(gt=0)
    notional: float = Field(gt=0)           # quantity × limit_price
    stop_loss: float
    take_profit: float
    witness_hash: str                       # Poseidon v2 integrity seal from Layer 1
    submitted_at: int = Field(default_factory=lambda: int(time.time() * 1000))
    expires_at: Optional[int] = None        # None = good-till-cancelled

    # mutable fields updated by the engine
    status: OrderStatus = OrderStatus.PENDING
    filled_qty: float = 0.0
    remaining_qty: float = 0.0

    @model_validator(mode="after")
    def _init_remaining(self) -> "InboundOrder":
        if self.remaining_qty == 0.0:
            self.remaining_qty = self.quantity
        return self

    model_config = {"validate_assignment": True}


class MatchedPair(BaseModel):
    """
    A single CoW match: one buy order paired with one sell order.
    Clearing price is the midpoint of both limit prices — both sides
    improve on their limit, capturing CoW surplus.
    """

    match_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    buy_order_id: str
    sell_order_id: str
    symbol: str
    clearing_price: float
    fill_quantity: float
    notional_value: float                   # clearing_price × fill_quantity
    buy_surplus: float                      # (buy.limit_price − clearing) × fill_qty
    sell_surplus: float                     # (clearing − sell.limit_price) × fill_qty
    buy_witness_hash: str
    sell_witness_hash: str
    matched_at: int = Field(default_factory=lambda: int(time.time() * 1000))


class Settlement(BaseModel):
    """
    Result of one CoW batch settlement round for a given symbol.
    Contains all MatchedPairs produced and the list of unmatched order IDs
    that remain in the queue.
    """

    settlement_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    batch_number: int
    symbol: str
    matches: list[MatchedPair] = Field(default_factory=list)
    unmatched_buy_ids: list[str] = Field(default_factory=list)
    unmatched_sell_ids: list[str] = Field(default_factory=list)
    total_volume: float = 0.0               # sum of notional_value across all matches
    total_matches: int = 0
    settled_at: int = Field(default_factory=lambda: int(time.time() * 1000))


class FillReceipt(BaseModel):
    """
    Confirmation issued to each side of a MatchedPair.
    Embeds the original witness_hash so the fill can be linked back to
    the Layer-1 ZK proof.
    """

    receipt_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    order_id: str
    match_id: str
    settlement_id: str
    symbol: str
    side: OrderSide
    fill_price: float
    fill_quantity: float
    surplus_per_unit: float                 # improvement vs limit price
    total_surplus: float                    # surplus_per_unit × fill_quantity
    witness_hash: str
    issued_at: int = Field(default_factory=lambda: int(time.time() * 1000))


# ── Intent / Batch / MatchResult ──────────────────────────────────────────────

class Intent(BaseModel):
    """
    Atomic trade intent emitted by a Layer-1 agent.

    Lighter than InboundOrder: no order-lifecycle state, no symbol routing —
    just the agent's identity, direction, size, price floor/ceiling, and the
    ZK witness hash that proves the intent was produced by a valid strategy run.
    """

    agent_id: str                           # opaque agent identifier
    symbol: Optional[str] = None
    side: OrderSide                         # BUY or SELL
    amount: float = Field(gt=0)             # base-asset quantity
    limit_price: float = Field(gt=0)        # worst acceptable execution price
    witness_hash: str                       # Poseidon v2 from Layer-1 Witness
    task_id: Optional[str] = None
    trace_id: Optional[str] = None
    order_id: Optional[str] = None
    nonce: Optional[str] = None
    model_version: Optional[str] = None
    circuit_version: Optional[str] = None
    proof_expires_at: Optional[int] = None
    public_inputs: Optional[list[int]] = None
    proof_receipt: Optional[dict[str, Any]] = None
    originating_principal_id: Optional[str] = None
    approval_request_id: Optional[str] = None
    approval_digest: Optional[str] = None
    coordination_batch_id: Optional[str] = None
    zk_proof: Optional[str] = None          # deprecated raw-proof compatibility
    timestamp: int = Field(default_factory=lambda: int(time.time() * 1000))
    schema_version: str = "1.0"


class NetExposure(BaseModel):
    """
    Residual unmatched exposure remaining after a CoW batch nets buy vs sell.

    side   — BUY if aggregate buy volume > sell volume (net long residual),
             SELL if aggregate sell volume > buy volume (net short residual),
             None if the batch was perfectly balanced.
    amount — absolute residual quantity (always ≥ 0).
    """

    side: Optional[OrderSide]               # None when buy_vol == sell_vol
    amount: float = Field(ge=0.0)


class MatchResult(BaseModel):
    """
    Summary produced by the CoW engine after processing one Batch.

    matched_volume  — total base-asset quantity that found a counterparty
                      internally (sum of all fill quantities in the batch).
    clearing_price  — volume-weighted average clearing price across all fills;
                      0.0 when no matches occurred.
    net_exposure    — residual buy or sell volume that could not be internally
                      netted and may need external routing (Layer 3).
    """

    matched_volume: float = Field(ge=0.0)
    clearing_price: float = Field(ge=0.0)   # VWAP of all fills in this batch
    net_exposure: NetExposure


class Batch(BaseModel):
    """
    A collection of Intents grouped for a single CoW settlement round.

    batch_id  — unique identifier assigned at creation time.
    intents   — ordered list of agent intents submitted before the batch closes.
    """

    batch_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    intents: list[Intent] = Field(default_factory=list)
