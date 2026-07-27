"""
src/layer3_stealth/shredder.py
───────────────────────────────
OrderShredder — splits a Layer-2 NetExposure into a sequence of child
fragments with randomised sizes and non-uniform execution timestamps.

Why shredding?
──────────────
A single large residual order telegraphs position size and direction to
the external venue.  Shredding disguises it as organic retail flow:

  • Gaussian-distributed sizes  — no two fragments are the same size;
    the distribution resembles natural order flow rather than robot-sliced
    equal pieces.

  • Exponential inter-arrival gaps — Poisson-process arrivals are
    indistinguishable from human order placement; equal gaps are a
    detectable bot signature.

  • min_lot_size guard  — prevents micro-fragments whose Gas / fee cost
    exceeds the execution value.  Excess amount after clamping is merged
    into the largest surviving fragment to preserve the original total.

ShredFragment schema
────────────────────
{
  "fragment_id"   : str        — UUID v4
  "parent_batch"  : str        — batch_id from BatchResult (traceability)
  "side"          : "BUY|SELL"
  "amount"        : float      — this fragment's base-asset quantity
  "execution_time": int        — Unix-ms scheduled dispatch time
  "lot_index"     : int        — 0-based position in the shred sequence
}
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from ..layer2_cow.models import NetExposure, OrderSide


# ── Default parameters ────────────────────────────────────────────────────────
DEFAULT_NUM_FRAGMENTS:    int   = 5      # target split count
DEFAULT_MIN_LOT_SIZE:     float = 0.001  # minimum fragment size (base asset)
DEFAULT_MEAN_INTERVAL_MS: float = 500.0  # mean gap between fragments (ms)
DEFAULT_GAS_MEAN:         float = 1.0    # gas_price_multiplier centre
DEFAULT_GAS_STD:          float = 0.05   # gas_price_multiplier spread (1-σ ≈ ±5%)
_GAS_MULTIPLIER_MIN:      float = 0.5    # hard floor — never less than half base
_GAS_MULTIPLIER_MAX:      float = 2.0    # hard ceiling — never more than 2× base


@dataclass
class ShredFragment:
    """One child order emitted by OrderShredder.split_order()."""

    fragment_id:          str
    parent_batch:         str
    side:                 OrderSide
    amount:               float
    execution_time:       int    # Unix milliseconds
    lot_index:            int
    gas_price_multiplier: float  # narrow-band N(1.0, 0.05), clipped to [0.5, 2.0]


class OrderShredder:
    """
    Splits a NetExposure residual into randomised child fragments.

    Parameters
    ----------
    min_lot_size : float
        Minimum fragment size in base-asset units.  Fragments that would
        fall below this threshold after Gaussian sampling are clipped to
        min_lot_size; the surplus is redistributed to the largest fragment
        so the total is always conserved exactly.
    num_fragments : int
        Target number of fragments.  Automatically reduced when
        min_lot_size × num_fragments > exposure.amount (prevents the
        floor constraint from making the split impossible).
    mean_interval_ms : float
        Mean inter-arrival gap in milliseconds for the exponential
        distribution.  Larger values spread fragments over more time.
    gas_price_mean : float
        Centre of the gas multiplier distribution (default 1.0 = base price).
    gas_price_std : float
        Standard deviation of the gas multiplier distribution (default 0.05).
        Each fragment independently samples N(gas_price_mean, gas_price_std),
        clipped to [_GAS_MULTIPLIER_MIN, _GAS_MULTIPLIER_MAX], so that no
        fragment pays less than half or more than double the base gas price.
        The narrow spread (±5%) makes fragments look like independent human
        submissions rather than a single bot using identical gas bids.
    seed : int | None
        Optional RNG seed for reproducible unit tests.
    """

    def __init__(
        self,
        min_lot_size:     float = DEFAULT_MIN_LOT_SIZE,
        num_fragments:    int   = DEFAULT_NUM_FRAGMENTS,
        mean_interval_ms: float = DEFAULT_MEAN_INTERVAL_MS,
        gas_price_mean:   float = DEFAULT_GAS_MEAN,
        gas_price_std:    float = DEFAULT_GAS_STD,
        seed:             Optional[int] = None,
    ) -> None:
        if min_lot_size <= 0:
            raise ValueError(f"min_lot_size must be positive, got {min_lot_size}")
        if num_fragments < 1:
            raise ValueError(f"num_fragments must be ≥ 1, got {num_fragments}")
        if mean_interval_ms <= 0:
            raise ValueError(f"mean_interval_ms must be positive, got {mean_interval_ms}")
        if gas_price_std < 0:
            raise ValueError(f"gas_price_std must be non-negative, got {gas_price_std}")

        self.min_lot_size     = min_lot_size
        self.num_fragments    = num_fragments
        self.mean_interval_ms = mean_interval_ms
        self.gas_price_mean   = gas_price_mean
        self.gas_price_std    = gas_price_std
        self._rng = np.random.default_rng(seed)

    # ── Public API ────────────────────────────────────────────────────────────

    def split_order(
        self,
        exposure:       NetExposure,
        batch_id:       str,
        base_time_ms:   Optional[int] = None,
    ) -> list[ShredFragment]:
        """
        Shred *exposure* into child fragments.

        Parameters
        ----------
        exposure : NetExposure
            Residual from BatchAuctionEngine (side + amount).
        batch_id : str
            Traceability tag — carried in every ShredFragment.
        base_time_ms : int | None
            Epoch-ms origin for the execution schedule.  Defaults to
            ``int(time.time() * 1000)`` when None.

        Returns
        -------
        list[ShredFragment]
            Ordered by execution_time (earliest first).
            Empty list when exposure.side is None or exposure.amount ≈ 0.
        """
        if exposure.side is None or exposure.amount < self.min_lot_size:
            return []

        if base_time_ms is None:
            import time
            base_time_ms = int(time.time() * 1000)

        n           = self._effective_n(exposure.amount)
        amounts     = self._gaussian_split(exposure.amount, n)
        times       = self._exponential_times(base_time_ms, n)
        multipliers = self._gaussian_multipliers(n)

        return [
            ShredFragment(
                fragment_id=str(uuid.uuid4()),
                parent_batch=batch_id,
                side=exposure.side,
                amount=float(amounts[i]),
                execution_time=int(times[i]),
                lot_index=i,
                gas_price_multiplier=float(multipliers[i]),
            )
            for i in range(n)
        ]

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _effective_n(self, total: float) -> int:
        """
        Clamp num_fragments so that min_lot_size × n ≤ total.
        Always returns at least 1.
        """
        max_n = max(1, int(total / self.min_lot_size))
        return min(self.num_fragments, max_n)

    def _gaussian_split(self, total: float, n: int) -> np.ndarray:
        """
        Return an array of *n* positive amounts that sum exactly to *total*.

        Algorithm
        ---------
        1. Draw from a half-normal (|N(0,1)|) to guarantee non-negative
           raw weights, then normalise to get fractional allocations.
        2. Scale by *total* to get raw amounts.
        3. Clamp each fragment to min_lot_size; redistribute the
           resulting floor_cost proportionally from the larger fragments.
        4. Correct floating-point rounding by adjusting the largest
           fragment so sum == total exactly.
        """
        raw    = np.abs(self._rng.standard_normal(n)) + 1e-12
        fracs  = raw / raw.sum()
        amounts = fracs * total

        # ── enforce min_lot_size ──────────────────────────────────────
        too_small = amounts < self.min_lot_size
        if too_small.any():
            n_small    = int(too_small.sum())
            floor_cost = self.min_lot_size * n_small
            amounts[too_small] = self.min_lot_size
            remainder = total - floor_cost
            large_mask = ~too_small
            large_sum  = amounts[large_mask].sum()
            if large_sum > 1e-12:
                amounts[large_mask] *= remainder / large_sum

        # ── fix floating-point residual in the largest fragment ───────
        largest_idx       = int(amounts.argmax())
        amounts[largest_idx] += total - amounts.sum()
        amounts[largest_idx]  = max(amounts[largest_idx], self.min_lot_size)

        return amounts

    def _exponential_times(self, base_ms: int, n: int) -> np.ndarray:
        """
        Return *n* execution timestamps (Unix-ms) drawn from a Poisson
        arrival process.

        Gap between consecutive fragments ~ Exp(mean_interval_ms).
        The first fragment is placed at base_ms + first_gap (never at
        base_ms itself) to avoid front-running the source batch.
        """
        gaps  = self._rng.exponential(scale=self.mean_interval_ms, size=n)
        times = (base_ms + np.cumsum(gaps)).astype(np.int64)
        return times

    def _gaussian_multipliers(self, n: int) -> np.ndarray:
        """
        Return *n* gas-price multipliers sampled from N(gas_price_mean,
        gas_price_std), hard-clipped to [_GAS_MULTIPLIER_MIN,
        _GAS_MULTIPLIER_MAX].

        The narrow default spread (std=0.05) means each fragment bids
        roughly ±5% around the current base gas price, making the
        fragment stream statistically indistinguishable from independent
        human submissions rather than a single bot using a fixed gas bid.
        """
        raw = self._rng.normal(loc=self.gas_price_mean,
                               scale=self.gas_price_std, size=n)
        return np.clip(raw, _GAS_MULTIPLIER_MIN, _GAS_MULTIPLIER_MAX)
