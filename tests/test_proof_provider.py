from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    FixtureProofProvider,
    MockProofProvider,
    ProofProviderError,
    ProofReceipt,
    ProofRequest,
    ProviderConfigurationError,
    VerificationContext,
    _call_ezkl,
    _proof_digest,
    build_proof_provider,
)


FIXTURE_DIR = Path(__file__).parents[1] / "src" / "privacy" / "fixtures"
FUTURE_MS = 4_102_444_800_000


def _request(**overrides) -> ProofRequest:
    values = {
        "task_id": "task-001",
        "order_id": "order-001",
        "witness": {"witness_version": "2.0.0"},
        "witness_commitment": "ab" * 32,
        "public_inputs": (10, 20, 30),
        "model_version": MODEL_VERSION,
        "circuit_version": CIRCUIT_VERSION,
        "nonce": "nonce-001",
        "expires_at": FUTURE_MS,
        "prover_inputs": {"prices": [3_000.0] * 20},
    }
    values.update(overrides)
    return ProofRequest(**values)


def _context(
    request: ProofRequest,
    *,
    now_ms: int = 2_000_000_000_000,
    **overrides,
) -> VerificationContext:
    values = {
        "task_id": request.task_id,
        "order_id": request.order_id,
        "witness_commitment": request.witness_commitment,
        "public_inputs": request.public_inputs,
        "model_version": request.model_version,
        "circuit_version": request.circuit_version,
        "nonce": request.nonce,
        "expires_at": request.expires_at,
        "now_ms": now_ms,
    }
    values.update(overrides)
    return VerificationContext(**values)


class TestFixtureProofProvider:
    def test_valid_proof_verifies(self):
        provider = FixtureProofProvider()
        request = _request()
        result = provider.verify(provider.prove(request), _context(request))
        assert result.valid is True
        assert result.provider == "fixture"

    def test_proof_content_tampering_fails(self):
        provider = FixtureProofProvider()
        request = _request()
        receipt = provider.prove(request)
        tampered = replace(receipt, proof=(receipt.proof or "") + "00")
        result = provider.verify(tampered, _context(request))
        assert result.valid is False
        assert result.error_code == "PROOF_DIGEST_MISMATCH"

    def test_public_inputs_tampering_fails(self):
        provider = FixtureProofProvider()
        request = _request()
        receipt = replace(provider.prove(request), public_inputs=(99, 20, 30))
        result = provider.verify(receipt, _context(request))
        assert result.valid is False
        assert result.error_code == "PUBLIC_INPUTS_MISMATCH"

    def test_witness_commitment_mismatch_fails(self):
        provider = FixtureProofProvider()
        request = _request()
        receipt = provider.prove(request)
        result = provider.verify(
            receipt,
            _context(request, witness_commitment="cd" * 32),
        )
        assert result.valid is False
        assert result.error_code == "WITNESS_COMMITMENT_MISMATCH"

    @pytest.mark.parametrize(
        ("field", "value", "code"),
        [
            ("task_id", "wrong-task", "TASK_ID_MISMATCH"),
            ("order_id", "wrong-order", "ORDER_ID_MISMATCH"),
        ],
    )
    def test_wrong_task_or_order_binding_fails(self, field, value, code):
        provider = FixtureProofProvider()
        request = _request()
        result = provider.verify(
            provider.prove(request),
            _context(request, **{field: value}),
        )
        assert result.valid is False
        assert result.error_code == code

    def test_nonce_mismatch_and_replay_fail(self):
        provider = FixtureProofProvider()
        request = _request()
        receipt = provider.prove(request)

        mismatch = provider.verify(
            receipt,
            _context(request, nonce="different-nonce"),
        )
        assert mismatch.error_code == "NONCE_MISMATCH"

        assert provider.verify(receipt, _context(request)).valid is True
        replay = provider.verify(receipt, _context(request))
        assert replay.valid is False
        assert replay.error_code == "NONCE_REPLAY"

    def test_expired_proof_fails(self):
        provider = FixtureProofProvider()
        request = _request(expires_at=2_100_000_000_000)
        result = provider.verify(
            provider.prove(request),
            _context(request, now_ms=2_100_000_000_001),
        )
        assert result.valid is False
        assert result.error_code == "PROOF_EXPIRED"

    @pytest.mark.parametrize(
        ("field", "value", "code"),
        [
            ("model_version", "other-model", "MODEL_VERSION_MISMATCH"),
            ("circuit_version", "other-circuit", "CIRCUIT_VERSION_MISMATCH"),
        ],
    )
    def test_version_mismatch_fails(self, field, value, code):
        provider = FixtureProofProvider()
        request = _request()
        result = provider.verify(
            provider.prove(request),
            _context(request, **{field: value}),
        )
        assert result.valid is False
        assert result.error_code == code

    def test_repository_valid_fixture_verifies(self):
        payload = json.loads(
            (FIXTURE_DIR / "valid_v1.json").read_text(encoding="utf-8")
        )
        request = ProofRequest(
            witness=None,
            prover_inputs={},
            **{
                **payload["request"],
                "public_inputs": tuple(payload["request"]["public_inputs"]),
            },
        )
        receipt = ProofReceipt.from_dict(payload["receipt"])
        result = FixtureProofProvider().verify(receipt, _context(request))
        assert payload["expected_valid"] is True
        assert result.valid is True

    def test_repository_invalid_fixture_is_not_accepted(self):
        payload = json.loads(
            (FIXTURE_DIR / "invalid_v1.json").read_text(encoding="utf-8")
        )
        request = ProofRequest(
            witness=None,
            prover_inputs={},
            **{
                **payload["request"],
                "public_inputs": tuple(payload["request"]["public_inputs"]),
            },
        )
        receipt = ProofReceipt.from_dict(payload["receipt"])
        result = FixtureProofProvider().verify(receipt, _context(request))
        assert payload["expected_valid"] is False
        assert result.valid is False
        assert result.error_code == payload["expected_error_code"]

    def test_fixture_provider_is_not_unconditional_true(self):
        provider = FixtureProofProvider()
        request = _request()
        receipt = provider.prove(request)
        forged_proof = "00" * 32
        forged = replace(
            receipt,
            proof=forged_proof,
            proof_digest=_proof_digest(forged_proof),
        )
        result = provider.verify(forged, _context(request))
        assert result.valid is False
        assert result.error_code == "FIXTURE_PROOF_INVALID"

    def test_malformed_receipt_type_is_rejected(self):
        provider = FixtureProofProvider()
        receipt_payload = provider.prove(_request()).to_dict()
        receipt_payload["proof"] = 123
        with pytest.raises(TypeError, match="proof must be"):
            ProofReceipt.from_dict(receipt_payload)


class TestProviderConfiguration:
    @pytest.mark.parametrize("provider_name", ["mock", "fixture"])
    def test_production_rejects_non_ezkl(self, provider_name):
        with pytest.raises(
            ProviderConfigurationError,
            match="PROVIDER_FORBIDDEN",
        ):
            build_proof_provider(
                app_env="production",
                provider_name=provider_name,
            )

    def test_production_missing_ezkl_config_fails_closed(self, monkeypatch):
        monkeypatch.delenv("ZK_WORK_DIR", raising=False)
        with pytest.raises(
            ProviderConfigurationError,
            match="EZKL_CONFIG_MISSING",
        ):
            build_proof_provider(
                app_env="production",
                provider_name="ezkl",
            )

    def test_production_missing_ezkl_artifacts_fails_closed(
        self, tmp_path, monkeypatch,
    ):
        monkeypatch.setenv("EZKL_WORKER_PYTHON", sys.executable)
        monkeypatch.setenv(
            "EZKL_ARTIFACT_MANIFEST", str(tmp_path / "manifest.json"),
        )
        with pytest.raises(
            ProviderConfigurationError,
            match="PROVIDER_UNHEALTHY",
        ):
            build_proof_provider(
                app_env="production",
                provider_name="ezkl",
                work_dir=tmp_path,
            )

    def test_test_environment_rejects_mock(self):
        with pytest.raises(
            ProviderConfigurationError,
            match="PROVIDER_FORBIDDEN",
        ):
            build_proof_provider(
                app_env="test",
                provider_name="mock",
            )

    def test_mock_is_explicitly_marked_and_development_only(self):
        provider = build_proof_provider(
            app_env="development",
            provider_name="mock",
        )
        assert isinstance(provider, MockProofProvider)
        assert provider.health_check().metadata["security"] == "none"

    def test_fixture_selection_does_not_construct_ezkl(self, monkeypatch):
        def _forbidden(*_args, **_kwargs):
            raise AssertionError("ordinary tests must not construct EZKL")

        monkeypatch.setattr(
            "src.privacy.proof_provider.EZKLProofProvider",
            _forbidden,
        )
        provider = build_proof_provider(
            app_env="test",
            provider_name="fixture",
        )
        assert isinstance(provider, FixtureProofProvider)


class TestPanicTranslation:
    def test_pyo3_panic_is_structured(self):
        PanicException = type(
            "PanicException",
            (BaseException,),
            {"__module__": "pyo3_runtime"},
        )

        def _panic():
            raise PanicException("rust panic")

        with pytest.raises(ProofProviderError) as raised:
            _call_ezkl("prove", _panic)
        assert raised.value.error_code == "EZKL_PANIC"
        assert raised.value.metadata["process_reusable"] is False

    def test_keyboard_interrupt_is_not_swallowed(self):
        with pytest.raises(KeyboardInterrupt):
            _call_ezkl(
                "prove",
                lambda: (_ for _ in ()).throw(KeyboardInterrupt()),
            )
