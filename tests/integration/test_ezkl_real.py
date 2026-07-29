"""Real EZKL integration. Run only with: pytest -m ezkl."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from src.privacy.ezkl_worker_client import EzklWorkerClient
from src.privacy.ezkl_worker_client import EzklWorkerError
from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    EZKLProofProvider,
    FixtureProofProvider,
    ProofRequest,
    VerificationContext,
)
from src.privacy.witness_generator import generate_witness, witness_to_field_elements

pytestmark = pytest.mark.ezkl

BUY = [3_100.0 + 5.0 * math.sin(index) for index in range(19)] + [2_800.0]
HOLD = [3_000.0 + 2.0 * math.sin(index) for index in range(20)]
SELL = [2_900.0 + 5.0 * math.sin(index) for index in range(19)] + [3_200.0]


def _request(prices, nonce):
    current = prices[-1]
    witness = generate_witness(
        prices=prices, current_price=current, fetched_at=1_700_000_000_000,
        symbol="ETH/USDT", exchange="binance", bb_upper=3_200.0,
        bb_middle=3_050.0, bb_lower=2_900.0, bb_bandwidth=0.098,
        signal="BUY", signal_reason="bounded stability input",
        total_equity=10_000.0, risk_cap=0.10,
        max_allowed_notional=1_000.0, action="BUY", order_type="LIMIT",
        quantity=0.1, entry_price=current, stop_loss=current * .98,
        take_profit=current * 1.04, notional=current * .1, confidence=.098,
    )
    return ProofRequest(
        task_id=f"real-ezkl-{nonce}", order_id=f"real-order-{nonce}",
        witness=witness, witness_commitment=witness["witness_hash"],
        public_inputs=tuple(witness_to_field_elements(witness)),
        model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        nonce=nonce, expires_at=4_102_444_800_000,
        prover_inputs={"prices": prices},
    )


def test_real_ezkl_worker_setup_prove_verify_stability(tmp_path):
    client = EzklWorkerClient(artifact_root=tmp_path, timeout_seconds=180)
    setup = client.setup(
        prices=BUY, model_version=MODEL_VERSION,
        circuit_version=CIRCUIT_VERSION,
    )
    assert setup.manifest_path is not None
    provider = EZKLProofProvider(
        client=client, work_dir=tmp_path, manifest_path=setup.manifest_path,
    )
    receipts = []
    for index, prices in enumerate((BUY, HOLD, SELL, BUY, HOLD)):
        request = _request(prices, f"nonce-{index}")
        receipt = provider.prove(request)
        result = provider.verify(
            receipt,
            VerificationContext.from_request(
                request, now_ms=2_000_000_000_000,
            ),
        )
        assert result.valid is True
        receipts.append((request, receipt))

    request, receipt = receipts[0]
    tampered = replace(
        receipt, proof=(receipt.proof or "")[:-2] + "00",
        proof_digest=receipt.proof_digest,
    )
    result = provider.verify(
        tampered,
        VerificationContext.from_request(
            request, now_ms=2_000_000_000_000,
        ),
    )
    assert result.valid is False
    public_tampered = replace(
        receipt, public_inputs=(receipt.public_inputs[0] + 1, *receipt.public_inputs[1:]),
    )
    result = provider.verify(
        public_tampered,
        VerificationContext.from_request(
            request, now_ms=2_000_000_000_000,
        ),
    )
    assert result.valid is False

    vk_path = setup.manifest_path.parent / "vk.key"
    valid_vk = vk_path.read_bytes()
    try:
        vk_path.write_bytes(valid_vk[:-1] + bytes([valid_vk[-1] ^ 1]))
        with pytest.raises(EzklWorkerError, match="EZKL_ARTIFACT_MISMATCH"):
            client.verify(
                proof=bytes.fromhex(receipt.proof or ""),
                manifest_path=setup.manifest_path,
                model_version=MODEL_VERSION,
                circuit_version=CIRCUIT_VERSION,
            )
    finally:
        vk_path.write_bytes(valid_vk)
    assert FixtureProofProvider().health_check().healthy
