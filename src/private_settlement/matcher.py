"""Deterministic integer-only uniform-price matcher for one private settlement batch."""

from dataclasses import dataclass
from typing import Literal

Side = Literal["BUY", "SELL"]


@dataclass(frozen=True)
class Intent:
    intent_id: str
    owner: str
    side: Side
    quantity_base_atoms: int
    limit_price_quote_atoms_per_base_atom: int
    max_pay_atoms: int
    min_receive_atoms: int
    nonce: int
    deadline: int


@dataclass(frozen=True)
class BatchInput:
    batch_id: str
    pair_id: str
    base_token: str
    quote_token: str
    base_decimals: int
    quote_decimals: int
    chain_id: int
    settlement_contract: str
    now: int
    intents: tuple[Intent, ...]


@dataclass(frozen=True)
class Fill:
    fill_index: int
    buy_intent_id: str
    sell_intent_id: str
    quantity_base_atoms: int
    price_quote_atoms_per_base_atom: int
    quote_amount_atoms: int


@dataclass(frozen=True)
class MatchResult:
    batch_id: str
    clearing_price_quote_atoms_per_base_atom: int
    total_base_atoms: int
    fills: tuple[Fill, ...]
    allocations: tuple[tuple[str, int], ...]
    unfilled: tuple[tuple[str, int], ...]


def _pro_rata(orders: list[Intent], target: int) -> dict[str, int]:
    total = sum(o.quantity_base_atoms for o in orders)
    if target == 0 or total == 0:
        return {o.intent_id: 0 for o in orders}
    floors = {o.intent_id: o.quantity_base_atoms * target // total for o in orders}
    remainders = {o.intent_id: o.quantity_base_atoms * target % total for o in orders}
    left = target - sum(floors.values())
    for order in sorted(orders, key=lambda o: (-remainders[o.intent_id], o.intent_id.lower()))[:left]:
        floors[order.intent_id] += 1
    return floors


def match_batch(batch: BatchInput) -> MatchResult:
    """Match one pair using max volume, midpoint price, pro-rata, largest remainder.

    Price is quote-token smallest units per base-token smallest unit. This makes
    fill quote amounts exact integer multiplication without floating point or rounding.
    """
    if not batch.intents:
        raise ValueError("EMPTY_BATCH")
    if batch.chain_id <= 0 or not batch.settlement_contract or not batch.batch_id:
        raise ValueError("INVALID_BATCH_DOMAIN")
    if not (0 <= batch.base_decimals <= 36 and 0 <= batch.quote_decimals <= 36):
        raise ValueError("INVALID_TOKEN_DECIMALS")
    seen_ids: set[str] = set()
    seen_owners: set[str] = set()
    seen_nonces: set[tuple[str, int]] = set()
    for o in batch.intents:
        if o.intent_id.lower() in seen_ids:
            raise ValueError("DUPLICATE_INTENT_ID")
        seen_ids.add(o.intent_id.lower())
        nonce_key = (o.owner.lower(), o.nonce)
        if nonce_key in seen_nonces:
            raise ValueError("DUPLICATE_OWNER_NONCE")
        if o.owner.lower() in seen_owners:
            raise ValueError("DUPLICATE_OWNER_INTENT")
        seen_owners.add(o.owner.lower())
        seen_nonces.add(nonce_key)
        if o.side not in ("BUY", "SELL") or o.quantity_base_atoms <= 0 or o.limit_price_quote_atoms_per_base_atom <= 0 or o.max_pay_atoms < 0 or o.min_receive_atoms < 0:
            raise ValueError("INVALID_INTENT")
        if o.deadline <= batch.now:
            raise ValueError("INTENT_EXPIRED")
        if o.quantity_base_atoms >= 2**256 or o.limit_price_quote_atoms_per_base_atom >= 2**256:
            raise ValueError("UINT256_OVERFLOW")

    buys = sorted((o for o in batch.intents if o.side == "BUY"), key=lambda o: o.intent_id.lower())
    sells = sorted((o for o in batch.intents if o.side == "SELL"), key=lambda o: o.intent_id.lower())
    if any(sum(o.quantity_base_atoms for o in side) >= 2**256 for side in (buys, sells)):
        raise ValueError("AGGREGATE_UINT256_OVERFLOW")
    candidates = sorted({o.limit_price_quote_atoms_per_base_atom for o in batch.intents})
    scored = []
    for price in candidates:
        demand = sum(o.quantity_base_atoms for o in buys if o.limit_price_quote_atoms_per_base_atom >= price)
        supply = sum(o.quantity_base_atoms for o in sells if o.limit_price_quote_atoms_per_base_atom <= price)
        scored.append((min(demand, supply), price))
    max_volume = max(volume for volume, _ in scored)
    if max_volume == 0:
        return MatchResult(batch.batch_id, 0, 0, (), tuple((o.intent_id, 0) for o in sorted(batch.intents, key=lambda x: x.intent_id.lower())), tuple((o.intent_id, o.quantity_base_atoms) for o in sorted(batch.intents, key=lambda x: x.intent_id.lower())))
    winning = [price for volume, price in scored if volume == max_volume]
    low, high = min(winning), max(winning)
    # Midpoint is integral; on an odd sum the lower integer is the frozen rule.
    clearing = (low + high) // 2
    eligible_buys = [o for o in buys if o.limit_price_quote_atoms_per_base_atom >= clearing]
    eligible_sells = [o for o in sells if o.limit_price_quote_atoms_per_base_atom <= clearing]
    buy_alloc = _pro_rata(eligible_buys, max_volume)
    sell_alloc = _pro_rata(eligible_sells, max_volume)
    allocations = {o.intent_id: (buy_alloc if o.side == "BUY" else sell_alloc).get(o.intent_id, 0) for o in batch.intents}
    for order in batch.intents:
        filled = allocations[order.intent_id]
        paid = filled * clearing if order.side == "BUY" else filled
        received = filled if order.side == "BUY" else filled * clearing
        if filled > 0 and (paid > order.max_pay_atoms or received < order.min_receive_atoms):
            raise ValueError("ALLOCATION_CONSTRAINT_FAILED")

    # Pair the sorted allocated queues deterministically. Each Fill is an exact
    # bilateral transfer leg; no quote rounding or cross-fill netting is implicit.
    buy_left = [[o.intent_id, buy_alloc.get(o.intent_id, 0)] for o in eligible_buys if buy_alloc.get(o.intent_id, 0)]
    sell_left = [[o.intent_id, sell_alloc.get(o.intent_id, 0)] for o in eligible_sells if sell_alloc.get(o.intent_id, 0)]
    fills: list[Fill] = []
    bi = si = 0
    while bi < len(buy_left) and si < len(sell_left):
        qty = min(buy_left[bi][1], sell_left[si][1])
        quote = qty * clearing
        if quote >= 2**256:
            raise ValueError("QUOTE_UINT256_OVERFLOW")
        fills.append(Fill(len(fills), buy_left[bi][0], sell_left[si][0], qty, clearing, quote))
        buy_left[bi][1] -= qty
        sell_left[si][1] -= qty
        if buy_left[bi][1] == 0:
            bi += 1
        if sell_left[si][1] == 0:
            si += 1
    if sum(f.quantity_base_atoms for f in fills) != max_volume:
        raise AssertionError("FILL_CONSERVATION_FAILED")
    ordered = sorted(batch.intents, key=lambda x: x.intent_id.lower())
    return MatchResult(
        batch.batch_id, clearing, max_volume, tuple(fills),
        tuple((o.intent_id, allocations[o.intent_id]) for o in ordered),
        tuple((o.intent_id, o.quantity_base_atoms - allocations[o.intent_id]) for o in ordered),
    )
