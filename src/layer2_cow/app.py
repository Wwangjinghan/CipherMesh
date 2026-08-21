"""Compatibility import and ASGI entry for the Layer 2 gateway.

New assembly code belongs in :mod:`src.layer2_cow.application`; endpoint and
worker behavior belongs in :mod:`src.layer2_cow.gateway`.  Existing imports of
``src.layer2_cow.app:app`` and endpoint helpers remain supported.
"""

from __future__ import annotations

from . import gateway as _gateway
from .application import create_app
from .gateway import *  # noqa: F401,F403 - deliberate compatibility surface
from .gateway import _batch_results


# A historical integration test adjusts this cadence through the old module.
# Keep that seam without making the compatibility module authoritative.
COW_TICK_SECONDS = _gateway.COW_TICK_SECONDS


async def cow_ticker_loop() -> None:
    _gateway.COW_TICK_SECONDS = COW_TICK_SECONDS
    await _gateway.cow_ticker_loop()


app = create_app()
