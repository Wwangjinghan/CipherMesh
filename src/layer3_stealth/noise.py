"""
src/layer3_stealth/noise.py
────────────────────────────
NoiseGenerator — injects small counter-direction "decoy" orders into a
shredded fragment stream to defeat on-chain clustering heuristics.

Why noise?
──────────
On-chain order-flow analytics group trades by direction, size, and timing.
A pure BUY stream of 7 fragments clustered within seconds is trivially
fingerprinted as a single institutional sweep.  Interspersing small SELL
decoys (and vice-versa) breaks the directional autocorrelation signal that
clustering algorithms rely on:

  • Counter-direction  — noise side is always opposite to the real side,
    preventing a clean directional run in the time-ordered tape.

  • Tiny size  — noise amount = U(1%, 5%) × mean(real fragment amounts),
    so noise notional is negligible (< 0.25 % of real volume) but still
    appears in the on-chain order tape.

  • Random insertion time  — drawn uniformly from [min_real_time,
    max_real_time], spreading decoys across the execution window rather
    than clustering them at the end.

mix_orders
──────────
Standalone function that merges a list of real ShredFragments and a list
of NoiseFragments into a single time-ordered sequence.  The caller drives
execution from the merged list without needing to distinguish real from
noise at dispatch time — the `is_noise` flag is available for post-trade
reconciliation and audit.

NoiseFragment schema
────────────────────
{
  "fragment_id"   : str        — UUID v4
  "parent_batch"  : str        — same batch_id as the real fragments
  "side"          : OrderSide  — always opposite to the real direction
  "amount"        : float      — tiny; U(noise_size_low, noise_size_high)
                                 × mean(real fragment amounts)
  "execution_time": int        — Unix-ms; uniform draw from real time window
  "lot_index"     : int        — 0-based index within the noise sequence
  "is_noise"      : bool       — always True; used for reconciliation
}
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional, Sequence, Union

import numpy as np

from ..layer2_cow.models import OrderSide
from .shredder import ShredFragment


# ── Default parameters ────────────────────────────────────────────────────────

# Noise count as a fraction of the real fragment count.
# A random ratio is drawn from this range each call to avoid a fixed signature.
DEFAULT_NOISE_RATIO_LOW:  float = 0.05   # 5 %
DEFAULT_NOISE_RATIO_HIGH: float = 0.10   # 10 %

# Noise amount as a fraction of mean(real fragment amounts).
DEFAULT_NOISE_SIZE_LOW:  float = 0.01   # 1 %
DEFAULT_NOISE_SIZE_HIGH: float = 0.05   # 5 %


# ── Data type ─────────────────────────────────────────────────────────────────

@dataclass
class NoiseFragment:
    """A single counter-direction decoy order produced by NoiseGenerator."""

    fragment_id:    str
    parent_batch:   str
    side:           OrderSide   # always opposite to the real direction
    amount:         float
    execution_time: int         # Unix milliseconds
    lot_index:      int
    is_noise:       bool = True


# Unified type for the merged stream
AnyFragment = Union[ShredFragment, NoiseFragment]


# ── NoiseGenerator ────────────────────────────────────────────────────────────

class NoiseGenerator:
    """
    Generates counter-direction decoy fragments for a real shred sequence.

    Parameters
    ----------
    noise_ratio_low / noise_ratio_high : float
        The number of noise fragments is ``ceil(n_real × ratio)`` where
        ``ratio ~ U(noise_ratio_low, noise_ratio_high)``.  The random
        ratio is re-drawn each call so no two batches share the same
        noise density.
    noise_size_low / noise_size_high : float
        Each noise fragment's amount is
        ``U(noise_size_low, noise_size_high) × mean(real_amounts)``.
        Keeping this well below 1.0 ensures noise notional stays tiny.
    seed : int | None
        Optional RNG seed for reproducible unit tests.
    """

    def __init__(
        self,
        noise_ratio_low:  float = DEFAULT_NOISE_RATIO_LOW,
        noise_ratio_high: float = DEFAULT_NOISE_RATIO_HIGH,
        noise_size_low:   float = DEFAULT_NOISE_SIZE_LOW,
        noise_size_high:  float = DEFAULT_NOISE_SIZE_HIGH,
        seed: Optional[int] = None,
    ) -> None:
        if not (0 < noise_ratio_low <= noise_ratio_high):
            raise ValueError(
                f"noise_ratio range invalid: [{noise_ratio_low}, {noise_ratio_high}]"
            )
        if not (0 < noise_size_low <= noise_size_high):
            raise ValueError(
                f"noise_size range invalid: [{noise_size_low}, {noise_size_high}]"
            )

        self.noise_ratio_low  = noise_ratio_low
        self.noise_ratio_high = noise_ratio_high
        self.noise_size_low   = noise_size_low
        self.noise_size_high  = noise_size_high
        self._rng = np.random.default_rng(seed)

    # ── Public API ────────────────────────────────────────────────────────────

    def generate(
        self,
        real_fragments: Sequence[ShredFragment],
        batch_id: str,
    ) -> list[NoiseFragment]:
        """
        Produce counter-direction decoy fragments for *real_fragments*.

        Parameters
        ----------
        real_fragments : sequence of ShredFragment
            The real child orders produced by OrderShredder.split_order().
            Must be non-empty; returns [] otherwise.
        batch_id : str
            Traceability tag — echoed into every NoiseFragment.

        Returns
        -------
        list[NoiseFragment]
            Unsorted (caller should use mix_orders to merge with real ones).
            Empty when real_fragments is empty.
        """
        if not real_fragments:
            return []

        real_side   = real_fragments[0].side
        noise_side  = OrderSide.SELL if real_side == OrderSide.BUY else OrderSide.BUY

        n_real      = len(real_fragments)
        n_noise     = self._sample_count(n_real)
        amounts     = self._sample_amounts(real_fragments, n_noise)
        times       = self._sample_times(real_fragments, n_noise)

        return [
            NoiseFragment(
                fragment_id=str(uuid.uuid4()),
                parent_batch=batch_id,
                side=noise_side,
                amount=float(amounts[i]),
                execution_time=int(times[i]),
                lot_index=i,
            )
            for i in range(n_noise)
        ]

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _sample_count(self, n_real: int) -> int:
        """Draw noise count: ceil(n_real × U(low, high)), minimum 1."""
        ratio = self._rng.uniform(self.noise_ratio_low, self.noise_ratio_high)
        return max(1, round(n_real * ratio))

    def _sample_amounts(
        self,
        real_fragments: Sequence[ShredFragment],
        n_noise: int,
    ) -> np.ndarray:
        """
        Each noise amount ~ U(size_low, size_high) × mean(real amounts).

        Using the mean of real amounts as the reference scale means noise
        stays proportional to the actual fragment sizes regardless of the
        absolute notional involved.
        """
        mean_real = np.mean([f.amount for f in real_fragments])
        scales    = self._rng.uniform(self.noise_size_low, self.noise_size_high, size=n_noise)
        return scales * mean_real

    def _sample_times(
        self,
        real_fragments: Sequence[ShredFragment],
        n_noise: int,
    ) -> np.ndarray:
        """
        Draw noise timestamps uniformly from [min_real_time, max_real_time].

        Inserting decoys inside the real execution window — rather than
        before or after — maximises disruption of time-based clustering:
        any window that captures a cluster of real orders will also capture
        at least some counter-direction noise.
        """
        times  = [f.execution_time for f in real_fragments]
        t_min  = min(times)
        t_max  = max(times)
        if t_min == t_max:
            # All real fragments share one timestamp — spread noise ±500 ms
            t_min -= 500
            t_max += 500
        return self._rng.integers(t_min, t_max + 1, size=n_noise)


# ── mix_orders ────────────────────────────────────────────────────────────────

def mix_orders(
    real_fragments:  Sequence[ShredFragment],
    noise_fragments: Sequence[NoiseFragment],
) -> list[AnyFragment]:
    """
    Merge real and noise fragments into a single time-ordered sequence.

    Ties in execution_time are broken by putting real fragments before noise
    so that a simultaneous real+noise pair always dispatches real first —
    avoiding a scenario where a decoy SELL lands on the tape a millisecond
    ahead of the first real BUY (which would look like a momentary short).

    Parameters
    ----------
    real_fragments  : ShredFragment sequence from OrderShredder.split_order()
    noise_fragments : NoiseFragment sequence from NoiseGenerator.generate()

    Returns
    -------
    list[AnyFragment]
        Combined list sorted by (execution_time, is_noise).
        Each element is either a ShredFragment or a NoiseFragment;
        callers can branch on ``isinstance(x, NoiseFragment)`` or
        check ``getattr(x, 'is_noise', False)``.
    """
    combined: list[AnyFragment] = list(real_fragments) + list(noise_fragments)
    combined.sort(
        key=lambda f: (f.execution_time, isinstance(f, NoiseFragment))
    )
    return combined
