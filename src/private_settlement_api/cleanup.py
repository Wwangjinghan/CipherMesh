"""Run bounded retention cleanup for terminal private settlement proposals."""
from __future__ import annotations

import json

from .config import PrivateSettlementConfig
from .lifecycle import BatchLifecycle


def main() -> None:
    lifecycle = BatchLifecycle(PrivateSettlementConfig.from_env())
    removed = lifecycle.cleanup_expired_payloads()
    print(json.dumps({"purgedBatches": removed, "policySeconds": lifecycle.config.raw_retention_seconds}))


if __name__ == "__main__":
    main()
