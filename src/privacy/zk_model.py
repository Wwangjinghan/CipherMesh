"""
CipherMesh — ZK-compatible Bollinger Band model
================================================
Re-implements Alpha_Agent's Bollinger Band strategy (src/agents/alpha.py) as a
torch.nn.Module whose computation graph is fully branchless, making it suitable
for export to a ZK proving system via torch.jit.trace or torch.export.

Design constraints vs. alpha.py
---------------------------------
1. No dynamic branches.
   torch.where replaces every if/else, so the computation graph has a fixed
   topology regardless of input values — required by ZK arithmetic circuits.

2. Population std (unbiased=False) instead of sample std.
   alpha.py uses statistics.stdev (denominator n-1).
   ZK circuits need a fixed, branchless arithmetic expression, so this model
   uses torch.std(unbiased=False) (denominator n).
   For window=20 the difference is a factor of sqrt(19/20) ≈ 0.975 (~2.5%).

3. Signal is encoded as a float scalar, not a string:
       0.0 = HOLD
       1.0 = BUY
       2.0 = SELL

Input / output contract
-----------------------
  x       : Tensor, shape (batch, window_size)
             Each row is a price window used for both BB calculation AND
             signal generation.  The last element x[:, -1] plays the role of
             current_price in alpha.py.
  returns : dict with keys
              "signal"    — Tensor (batch,)  values in {0.0, 1.0, 2.0}
              "upper"     — Tensor (batch,)
              "middle"    — Tensor (batch,)
              "lower"     — Tensor (batch,)
              "bandwidth" — Tensor (batch,)
"""

from __future__ import annotations

from typing import NamedTuple

import torch
import torch.nn as nn

# Numeric signal constants — mirror alpha.py string labels
SIGNAL_HOLD: float = 0.0
SIGNAL_BUY:  float = 1.0
SIGNAL_SELL: float = 2.0

_SIGNAL_NAMES: dict[int, str] = {0: "HOLD", 1: "BUY", 2: "SELL"}


class BBOutput(NamedTuple):
    """
    Output of BollingerBandModel.forward().

    Using NamedTuple (not dict) so torch.jit.trace can reason about the
    output structure statically — required for ZK graph export.
    """
    signal:    torch.Tensor   # shape (batch,)  values in {0.0, 1.0, 2.0}
    upper:     torch.Tensor   # shape (batch,)
    middle:    torch.Tensor   # shape (batch,)
    lower:     torch.Tensor   # shape (batch,)
    bandwidth: torch.Tensor   # shape (batch,)


def decode_signal(signal: torch.Tensor) -> list[str]:
    """Convert numeric signal tensor to human-readable label list."""
    return [_SIGNAL_NAMES.get(int(v.item()), "UNKNOWN") for v in signal]


class BollingerBandModel(nn.Module):
    """
    Branchless Bollinger Band classifier for ZK export.

    Mirrors Alpha_Agent logic from src/agents/alpha.py with the following
    adaptations required for ZK circuit compatibility:
      - torch.where  instead of if/else
      - population σ instead of sample σ  (see module docstring)

    Parameters
    ----------
    window_size : int
        Number of prices in the input window.  Must match the ``bb_window``
        used in the live pipeline (default 20).
    std_mult : float
        Band-width multiplier, equivalent to ``bb_std`` in alpha.py (default 2.0).
    """

    def __init__(self, window_size: int = 20, std_mult: float = 2.0) -> None:
        super().__init__()
        self.window_size = window_size
        # Register as buffer so it is saved/loaded with the model state
        # and moves with the model when .to(device) is called.
        self.register_buffer("std_mult", torch.tensor(std_mult, dtype=torch.float32))

    # ── forward ───────────────────────────────────────────────────────────────

    def forward(self, x: torch.Tensor) -> BBOutput:
        """
        Parameters
        ----------
        x : Tensor, shape (batch, window_size)

        Returns
        -------
        BBOutput (NamedTuple)
          .signal    : Tensor (batch,)  — 0.0=HOLD, 1.0=BUY, 2.0=SELL
          .upper     : Tensor (batch,)
          .middle    : Tensor (batch,)
          .lower     : Tensor (batch,)
          .bandwidth : Tensor (batch,)
        """
        # ── Bollinger Band computation ─────────────────────────────────────────
        # middle = SMA — identical to statistics.mean in alpha.py
        middle = x.mean(dim=1)

        # sigma uses population std (unbiased=False, denominator=n)
        # alpha.py uses statistics.stdev (denominator=n-1); see module note.
        sigma = x.std(dim=1, unbiased=False)

        upper = middle + self.std_mult * sigma
        lower = middle - self.std_mult * sigma

        # bandwidth = (upper - lower) / middle
        # Guard against zero middle with torch.where (no branching).
        safe_middle = torch.where(
            middle.abs() > 1e-10,
            middle,
            torch.ones_like(middle),
        )
        bandwidth = (upper - lower) / safe_middle

        # ── current price: last element of each window ────────────────────────
        # Equivalent to current_price in PipelineState / alpha.py
        price = x[:, -1]

        # ── branchless signal assignment ──────────────────────────────────────
        # BUY  : price < lower   → 1.0
        # SELL : price > upper   → 2.0
        # HOLD : otherwise       → 0.0
        #
        # price cannot be simultaneously below lower AND above upper, so
        # BUY and SELL conditions are mutually exclusive; BUY takes priority
        # in the nested torch.where to be explicit.
        buy_mask  = price < lower
        sell_mask = price > upper

        signal = torch.where(
            buy_mask,
            torch.full_like(price, SIGNAL_BUY),
            torch.where(
                sell_mask,
                torch.full_like(price, SIGNAL_SELL),
                torch.full_like(price, SIGNAL_HOLD),
            ),
        )

        return BBOutput(
            signal=signal,
            upper=upper,
            middle=middle,
            lower=lower,
            bandwidth=bandwidth,
        )
