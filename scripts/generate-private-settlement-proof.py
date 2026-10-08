"""Generate a genuine local EZKL proof JSON for the Private Settlement demo.

The output is runtime data and must not be committed. The proof establishes the
configured Bollinger signal only; the Flask service separately binds it to the
wallet-signed intent through application checks.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.privacy.ezkl_worker_client import EzklWorkerClient
from src.privacy.proof_provider import CIRCUIT_VERSION, MODEL_VERSION


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=("BUY", "SELL"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=Path(os.getenv(
        "PRIVATE_SETTLEMENT_ARTIFACT_MANIFEST",
        ".runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json",
    )))
    parser.add_argument("--artifact-root", type=Path, default=Path(os.getenv(
        "EZKL_ARTIFACT_ROOT", ".runtime/zk-artifacts",
    )))
    args = parser.parse_args()
    if not args.manifest.is_file():
        raise SystemExit(
            f"EZKL manifest not found: {args.manifest}. Restore the Phase 2A bundle "
            "with `python -m src.cli --profile demo-real-zk zk-demo`."
        )
    prices = ([3100.0 + 5.0 * math.sin(i) for i in range(19)] + [2800.0]
              if args.side == "BUY" else
              [2900.0 + 5.0 * math.sin(i) for i in range(19)] + [3200.0])
    client = EzklWorkerClient(artifact_root=args.artifact_root, timeout_seconds=180)
    result = client.prove(prices=prices, manifest_path=args.manifest,
                          model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION)
    if not result.proof_hex:
        raise SystemExit("EZKL worker returned no proof bytes.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(bytes.fromhex(result.proof_hex))
    print(f"Wrote real {args.side} EZKL proof JSON to {args.output} ({len(result.proof_hex) // 2} bytes).")


if __name__ == "__main__":
    main()
