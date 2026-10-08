"""Real EZKL proof probe for the Private Settlement intent-binding feasibility audit.

Uses the existing local Bollinger artifact bundle (never Fixture/Mock). The
script generates one proof, verifies it through EZKL, then re-verifies the same
proof after changing application receipt metadata. It is an audit reproducer,
not a production adapter or API.

Example:
  python experiments/ezkl/private-settlement_binding_probe.py
  python experiments/ezkl/private-settlement_binding_probe.py --manifest .runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.privacy.ezkl_worker_client import EzklWorkerClient  # noqa: E402
from src.privacy.proof_provider import (  # noqa: E402
    CIRCUIT_VERSION,
    MODEL_VERSION,
    EZKLProofProvider,
    ProofRequest,
    VerificationContext,
)
from src.privacy.ezkl_worker_protocol import file_digest  # noqa: E402
from src.layer2_cow.models import Intent, OrderSide  # noqa: E402


def _provider(root: Path, manifest: Path) -> EZKLProofProvider:
    client = EzklWorkerClient(artifact_root=root, timeout_seconds=180)
    return EZKLProofProvider(
        client=client,
        work_dir=root,
        manifest_path=manifest,
        timeout_seconds=180,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--manifest",
        default=".runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json",
    )
    args = parser.parse_args()
    manifest = (ROOT / args.manifest).resolve()
    if not manifest.is_file():
        raise SystemExit(f"real EZKL manifest not found: {manifest}")
    root = manifest.parents[2]
    prices = [3_100.0 + 5.0 * math.sin(i) for i in range(19)] + [2_800.0]

    request = ProofRequest(
        task_id="private-settlement-feasibility-task",
        order_id="intent-original-001",
        witness=None,
        witness_commitment="ab" * 32,
        # Deliberately ordinary application metadata. EZKLProofProvider.prove
        # currently forwards only prover_inputs['prices'] to the worker.
        public_inputs=(101, 202, 303),
        model_version=MODEL_VERSION,
        circuit_version=CIRCUIT_VERSION,
        nonce="private-settlement-probe-nonce-001",
        expires_at=4_102_444_800_000,
        prover_inputs={"prices": prices},
    )
    provider = _provider(root, manifest)
    started = time.perf_counter()
    receipt = provider.prove(request)
    prove_seconds = time.perf_counter() - started
    context = VerificationContext.from_request(request)

    intent = Intent(
        agent_id="private-settlement-probe-user",
        side=OrderSide.BUY,
        amount=0.1,
        limit_price=2_800.0,
        witness_hash=receipt.witness_commitment,
        task_id=request.task_id,
        order_id=request.order_id,
        nonce=request.nonce,
        model_version=request.model_version,
        circuit_version=request.circuit_version,
        proof_expires_at=request.expires_at,
        public_inputs=list(request.public_inputs),
        proof_receipt=receipt.to_dict(),
    )

    def context_from_intent(value: Intent) -> VerificationContext:
        return VerificationContext(
            task_id=value.task_id or "",
            order_id=value.order_id or "",
            witness_commitment=value.witness_hash,
            public_inputs=tuple(value.public_inputs or ()),
            model_version=value.model_version or "",
            circuit_version=value.circuit_version or "",
            nonce=value.nonce or "",
            expires_at=value.proof_expires_at or 0,
        )

    proof_json = json.loads(bytes.fromhex(receipt.proof or ""))
    raw_instances = proof_json.get("instances", [[]])[0]
    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    input_count = math.prod(manifest_data.get("input_shape", []))
    settings = json.loads((manifest.parent / "settings.json").read_text(encoding="utf-8"))
    output_scales = settings.get("model_output_scales", [])
    if len(output_scales) != 5 or len(raw_instances) != input_count + len(output_scales):
        raise RuntimeError("unexpected public-instance layout for pinned Bollinger artifact")
    raw_outputs = [
        int.from_bytes(bytes.fromhex(value.removeprefix("0x")), "little")
        for value in raw_instances[input_count:]
    ]
    output_values = [
        value / (2 ** int(scale))
        for value, scale in zip(raw_outputs, output_scales, strict=True)
    ]

    started = time.perf_counter()
    raw_verify = provider.client.verify(
        proof=bytes.fromhex(receipt.proof or ""),
        manifest_path=manifest,
        model_version=request.model_version,
        circuit_version=request.circuit_version,
    )
    raw_verify_seconds = time.perf_counter() - started

    started = time.perf_counter()
    baseline = provider.verify(receipt, context)
    baseline_seconds = time.perf_counter() - started

    # Each check uses a fresh provider so in-memory nonce replay defense does
    # not mask the specific metadata-binding behavior being tested.
    cases = []

    def reverify(name: str, changed_receipt, changed_context) -> None:
        started_case = time.perf_counter()
        result = _provider(root, manifest).verify(changed_receipt, changed_context)
        cases.append({
            "case": name,
            "application_provider_valid": result.valid,
            "error_code": result.error_code,
            "real_ezkl_verify_seconds": round(time.perf_counter() - started_case, 3),
        })

    reverify(
        "changed_receipt_intent_id_only_rejected_by_application_context",
        replace(receipt, order_id="intent-other-999"),
        context,
    )
    reverify(
        "same_proof_rebound_to_different_intent_id",
        replace(receipt, order_id="intent-other-999"),
        replace(context, order_id="intent-other-999"),
    )
    reverify(
        "changed_receipt_commitment_only_rejected_by_application_context",
        replace(receipt, witness_commitment="cd" * 32),
        context,
    )
    reverify(
        "changed_receipt_public_inputs_only_rejected_by_application_context",
        replace(receipt, public_inputs=(909, 808, 707)),
        context,
    )
    reverify(
        "same_proof_rebound_to_different_witness_commitment_and_public_inputs",
        replace(
            receipt,
            witness_commitment="cd" * 32,
            public_inputs=(909, 808, 707),
        ),
        replace(
            context,
            witness_commitment="cd" * 32,
            public_inputs=(909, 808, 707),
        ),
    )
    changed_metadata = dict(receipt.metadata)
    changed_metadata.update({
        "claimed_signal": "SELL",
        "intent_side": "SELL",
        "intent_quantity_base": 999_000_000,
        "intent_limit_price": 1,
    })
    reverify(
        "same_receipt_reused_after_intent_side_amount_and_limit_change",
        receipt,
        context_from_intent(intent.model_copy(update={
            "side": OrderSide.SELL,
            "amount": 999.0,
            "limit_price": 1.0,
        })),
    )
    reverify(
        "same_proof_with_changed_unchecked_metadata_signal_side_and_amount",
        replace(receipt, metadata=changed_metadata),
        context,
    )
    changed_proof_json = json.loads(bytes.fromhex(receipt.proof or ""))
    proof_body = bytearray(changed_proof_json["proof"])
    proof_body[-1] ^= 1
    changed_proof_json["proof"] = list(proof_body)
    changed_proof_json["hex_proof"] = "0x" + proof_body.hex()
    changed_proof = json.dumps(changed_proof_json, separators=(",", ":")).encode().hex()
    reverify(
        "changed_proof_body_with_recomputed_receipt_proof_digest",
        replace(
            receipt,
            proof=changed_proof,
            proof_digest=hashlib.sha256(changed_proof.encode()).hexdigest(),
        ),
        context,
    )

    output = {
        "mode": "real_ezkl_only",
        "manifest": str(manifest.relative_to(ROOT)),
        "manifest_digest_sha256": file_digest(manifest),
        "model_version": request.model_version,
        "circuit_version": request.circuit_version,
        "proof_digest_sha256": receipt.proof_digest,
        "proof_bytes": len(bytes.fromhex(receipt.proof or "")),
        "proof_public_instance_count_from_actual_ezkl_json": len(raw_instances),
        "proof_public_model_input_count_from_manifest_shape": input_count,
        "proof_raw_output_instances": [f"0x{value:064x}" for value in raw_outputs],
        "manifest_model_output_scales": output_scales,
        "proof_outputs_decoded_from_raw_instances_signal_upper_middle_lower_bandwidth": output_values,
        "proof_provider": receipt.provider,
        "prove_seconds": round(prove_seconds, 3),
        "raw_ezkl_verify_valid": bool(raw_verify.response.verification_result),
        "raw_ezkl_verify_seconds": round(raw_verify_seconds, 3),
        "baseline_application_and_ezkl_valid": baseline.valid,
        "baseline_verify_seconds": round(baseline_seconds, 3),
        "request_public_inputs": list(request.public_inputs),
        "receipt_metadata": dict(receipt.metadata),
        "counterexamples": cases,
        "conclusion": (
            "The EZKL proof is valid for the configured price-window circuit. "
            "Application receipt identifiers/commitments/public_inputs are not "
            "cryptographically tied to that proof by this provider path."
        ),
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    expected_cases = {
        "changed_receipt_intent_id_only_rejected_by_application_context": False,
        "same_proof_rebound_to_different_intent_id": True,
        "changed_receipt_commitment_only_rejected_by_application_context": False,
        "same_proof_rebound_to_different_witness_commitment_and_public_inputs": True,
        "changed_receipt_public_inputs_only_rejected_by_application_context": False,
        "same_receipt_reused_after_intent_side_amount_and_limit_change": True,
        "same_proof_with_changed_unchecked_metadata_signal_side_and_amount": True,
        "changed_proof_body_with_recomputed_receipt_proof_digest": False,
    }
    observed_cases = {case["case"]: case["application_provider_valid"] for case in cases}
    return 0 if (
        baseline.valid
        and bool(raw_verify.response.verification_result)
        and output_values
        and int(output_values[0]) == 1
        and observed_cases == expected_cases
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
