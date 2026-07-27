"""Real EZKL integration. Run only with: pytest -m ezkl."""

from __future__ import annotations

import math

import pytest

from src.privacy.ezkl_manager import EzklManager
from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    EZKLProofProvider,
    ProofRequest,
    VerificationContext,
    _call_ezkl,
)
from src.privacy.witness_generator import generate_witness, witness_to_field_elements

pytestmark = pytest.mark.ezkl

PRICES = [3_100.0 + 5.0 * math.sin(index) for index in range(19)] + [2_800.0]


def test_real_ezkl_setup_prove_verify(tmp_path):
    manager = EzklManager(window_size=20, std_mult=2.0, work_dir=tmp_path)
    manager.export_onnx()
    manager.generate_ezkl_settings(calibration_prices=PRICES)
    _call_ezkl("setup", manager.perform_setup)

    witness = generate_witness(
        prices=PRICES,
        current_price=2_800.0,
        fetched_at=1_700_000_000_000,
        symbol="ETH/USDT",
        exchange="binance",
        bb_upper=3_200.0,
        bb_middle=3_050.0,
        bb_lower=2_900.0,
        bb_bandwidth=0.098,
        signal="BUY",
        signal_reason="price below lower band",
        total_equity=10_000.0,
        risk_cap=0.10,
        max_allowed_notional=1_000.0,
        action="BUY",
        order_type="LIMIT",
        quantity=0.1,
        entry_price=2_800.0,
        stop_loss=2_744.0,
        take_profit=2_912.0,
        notional=280.0,
        confidence=0.098,
    )
    request = ProofRequest(
        task_id="real-ezkl-task",
        order_id="real-ezkl-order",
        witness=witness,
        witness_commitment=witness["witness_hash"],
        public_inputs=tuple(witness_to_field_elements(witness)),
        model_version=MODEL_VERSION,
        circuit_version=CIRCUIT_VERSION,
        nonce="real-ezkl-nonce",
        expires_at=4_102_444_800_000,
        prover_inputs={"prices": PRICES},
    )
    provider = EZKLProofProvider(manager=manager)
    receipt = provider.prove(request)
    result = provider.verify(
        receipt,
        VerificationContext.from_request(
            request,
            now_ms=2_000_000_000_000,
        ),
    )
    assert result.valid is True
