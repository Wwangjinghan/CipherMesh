"""Run bounded retention cleanup for terminal SC6113 proposal payloads."""
from __future__ import annotations

import json

from .config import SC6113Config
from .lifecycle import BatchLifecycle


def main() -> None:
    lifecycle = BatchLifecycle(SC6113Config.from_env())
    removed = lifecycle.cleanup_expired_payloads()
    print(json.dumps({"purgedBatches": removed, "policySeconds": lifecycle.config.raw_retention_seconds}))


if __name__ == "__main__":
    main()
