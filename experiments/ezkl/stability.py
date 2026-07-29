from __future__ import annotations

import json
import math
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.privacy.ezkl_worker_client import EzklWorkerClient
from src.privacy.proof_provider import CIRCUIT_VERSION, MODEL_VERSION


BUY = [3100 + 5 * math.sin(i) for i in range(19)] + [2800]
HOLD = [3000 + 2 * math.sin(i) for i in range(20)]
SELL = [2900 + 5 * math.sin(i) for i in range(19)] + [3200]


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)]


def main():
    output = Path(__file__).with_name("results")
    root = output / "stability-worker"
    client = EzklWorkerClient(artifact_root=root, timeout_seconds=180)
    started = time.perf_counter()
    setup = client.setup(
        prices=BUY, model_version=MODEL_VERSION,
        circuit_version=CIRCUIT_VERSION,
    )
    setup_seconds = time.perf_counter() - started
    prove_times, verify_times, proof_sizes = [], [], []
    proofs = []
    for prices in (BUY, HOLD, SELL, BUY, HOLD):
        started = time.perf_counter()
        proof = client.prove(
            prices=prices, manifest_path=setup.manifest_path,
            model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        )
        prove_times.append(time.perf_counter() - started)
        proof_bytes = bytes.fromhex(proof.proof_hex or "")
        proof_sizes.append(len(proof_bytes))
        started = time.perf_counter()
        verified = client.verify(
            proof=proof_bytes, manifest_path=setup.manifest_path,
            model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        )
        verify_times.append(time.perf_counter() - started)
        assert verified.response.verification_result is True
        proofs.append(proof_bytes)
    tampered = bytearray(proofs[0])
    tampered[-1] ^= 1
    tamper_rejected = False
    try:
        result = client.verify(
            proof=bytes(tampered), manifest_path=setup.manifest_path,
            model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        )
        tamper_rejected = result.response.verification_result is False
    except Exception:
        tamper_rejected = True

    def concurrent(prices):
        return client.prove(
            prices=prices, manifest_path=setup.manifest_path,
            model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        ).response.proof_digest

    with ThreadPoolExecutor(max_workers=2) as executor:
        concurrent_digests = list(executor.map(concurrent, (BUY, SELL)))
    bundle = setup.manifest_path.parent
    sizes = {
        path.name: path.stat().st_size for path in bundle.iterdir() if path.is_file()
    }
    summary = {
        "setup_seconds": setup_seconds,
        "prove_seconds": {
            "count": len(prove_times), "mean": statistics.mean(prove_times),
            "p50": percentile(prove_times, .5), "p95": percentile(prove_times, .95),
        },
        "verify_seconds": {
            "count": len(verify_times), "mean": statistics.mean(verify_times),
            "p50": percentile(verify_times, .5), "p95": percentile(verify_times, .95),
        },
        "proof_sizes": proof_sizes,
        "continuous_success_rate": 1.0,
        "inputs": ["BUY", "HOLD", "SELL", "BUY", "HOLD"],
        "tampered_proof_rejected": tamper_rejected,
        "concurrent_prove_count": len(concurrent_digests),
        "concurrent_proof_digests_unique": len(set(concurrent_digests)),
        "artifact_sizes": sizes,
        "peak_memory": "unavailable",
    }
    (output / "stability_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
