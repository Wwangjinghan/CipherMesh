"""
Poseidon v2 tests for src/privacy/witness_generator.py.

Run: pytest tests/layer1/test_witness.py -v
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from src.privacy.witness_generator import (
    MAX_FIELD_VALUE,
    PRICE_SCALE,
    RATIO_SCALE,
    _commit_decision,
    _commit_prices,
    _commit_witness,
    _normalise_signal_reason,
    _reason_digest,
    generate_witness,
    witness_to_field_elements,
)
from src.privacy.proof_provider import FixtureProofProvider


def _sample_kwargs(**overrides) -> dict:
    base = dict(
        prices=[65_000.0 + i * 10 for i in range(40)],
        current_price=64_200.0,
        fetched_at=1_700_000_000_000,
        symbol="BTC/USDT",
        exchange="binance",
        bb_upper=66_500.0,
        bb_middle=65_000.0,
        bb_lower=63_500.0,
        bb_bandwidth=0.046153,
        signal="BUY",
        signal_reason="price below lower band",
        total_equity=10_000.0,
        risk_cap=0.10,
        max_allowed_notional=1_000.0,
        action="BUY",
        order_type="LIMIT",
        quantity=0.001,
        entry_price=64_200.0,
        stop_loss=62_916.0,
        take_profit=66_768.0,
        notional=64.20,
        confidence=0.046153,
    )
    base.update(overrides)
    return base


def _recompute_witness_hash(witness: dict) -> str:
    return _commit_witness(
        witness["witness_version"],
        witness["created_at"],
        witness["market_snapshot"],
        witness["risk_params"],
        witness["decision_summary"],
        witness["decision_hash"],
    )


@pytest.fixture(autouse=True)
def _isolate_unit_tests_from_ezkl(monkeypatch):
    """Orchestrator unit tests must not invoke the platform-dependent prover."""
    monkeypatch.setattr(
        "src.agents.orchestrator.get_proof_provider",
        lambda: FixtureProofProvider(),
    )


class TestPoseidonCommitments:
    def test_same_input_produces_same_complete_witness(self):
        kwargs = _sample_kwargs()
        reversed_kwargs = dict(reversed(list(kwargs.items())))
        with patch("src.privacy.witness_generator.time.time", return_value=1_700_000_000.0):
            first = generate_witness(**kwargs)
            second = generate_witness(**reversed_kwargs)
        assert first == second

    @pytest.mark.parametrize(
        ("field", "replacement", "commitment"),
        [
            ("prices", [65_001.0] + [65_000.0 + i * 10 for i in range(1, 40)], "prices"),
            ("quantity", 0.002, "decision"),
            ("signal_reason", "different reason", "witness"),
            ("risk_cap", 0.20, "witness"),
        ],
    )
    def test_critical_input_change_changes_commitment(
        self, field, replacement, commitment
    ):
        with patch("src.privacy.witness_generator.time.time", return_value=1_700_000_000.0):
            original = generate_witness(**_sample_kwargs())
            changed = generate_witness(**_sample_kwargs(**{field: replacement}))

        if commitment == "prices":
            assert (
                original["market_snapshot"]["prices_commitment"]
                != changed["market_snapshot"]["prices_commitment"]
            )
        elif commitment == "decision":
            assert original["decision_hash"] != changed["decision_hash"]
        assert original["witness_hash"] != changed["witness_hash"]

    def test_dict_insertion_order_does_not_change_decision_commitment(self):
        witness = generate_witness(**_sample_kwargs())
        decision = witness["decision_summary"]
        reordered = dict(reversed(list(decision.items())))
        assert _commit_decision(decision) == _commit_decision(reordered)

    def test_equivalent_int_and_float_forms_have_same_commitment(self):
        integer_prices = [65_000, 65_010, 65_020]
        float_prices = [65_000.0, 65_010.0, 65_020.0]
        assert _commit_prices(integer_prices) == _commit_prices(float_prices)

    def test_reason_normalisation_is_stable(self):
        first = "  Price   BELOW\nLower Band  "
        second = "price below lower band"
        assert _normalise_signal_reason(first) == second
        assert _reason_digest(first) == _reason_digest(second)

    def test_free_text_reason_is_not_stored_as_public_plaintext(self):
        secret_text = "deterministic display text, not public reasoning"
        witness = generate_witness(**_sample_kwargs(signal_reason=secret_text))
        snapshot = witness["market_snapshot"]
        assert "signal_reason" not in snapshot
        assert secret_text not in str(snapshot)
        assert snapshot["signal_reason_digest"] == _reason_digest(secret_text)

    def test_reason_code_change_updates_witness_commitment(self):
        with patch("src.privacy.witness_generator.time.time", return_value=1_700_000_000.0):
            first = generate_witness(
                **_sample_kwargs(reason_code="BB_PRICE_BELOW_LOWER")
            )
            second = generate_witness(
                **_sample_kwargs(reason_code="RISK_OVERRIDE_APPROVED")
            )
        assert first["witness_hash"] != second["witness_hash"]

    def test_evidence_reference_tampering_updates_witness_commitment(self):
        with patch("src.privacy.witness_generator.time.time", return_value=1_700_000_000.0):
            first = generate_witness(**_sample_kwargs())
            second = generate_witness(
                **_sample_kwargs(evidence_refs=["tampered.reference"])
            )
        assert first["witness_hash"] != second["witness_hash"]


class TestGenerateWitness:
    def test_returns_all_required_keys(self):
        witness = generate_witness(**_sample_kwargs())
        assert set(witness) == {
            "witness_version",
            "created_at",
            "market_snapshot",
            "risk_params",
            "decision_summary",
            "decision_hash",
            "witness_hash",
        }

    def test_commitment_chain_is_internally_consistent(self):
        kwargs = _sample_kwargs()
        witness = generate_witness(**kwargs)
        assert witness["market_snapshot"]["prices_commitment"] == _commit_prices(
            kwargs["prices"]
        )
        assert witness["decision_hash"] == _commit_decision(
            witness["decision_summary"]
        )
        assert witness["witness_hash"] == _recompute_witness_hash(witness)

    def test_tampering_decision_changes_decision_and_witness_commitments(self):
        witness = generate_witness(**_sample_kwargs())
        tampered = dict(witness)
        tampered["decision_summary"] = dict(witness["decision_summary"])
        tampered["decision_summary"]["quantity"] = 2.0
        tampered["decision_hash"] = _commit_decision(tampered["decision_summary"])

        assert tampered["decision_hash"] != witness["decision_hash"]
        assert _recompute_witness_hash(tampered) != witness["witness_hash"]

    def test_version_is_poseidon_v2(self):
        assert generate_witness(**_sample_kwargs())["witness_version"] == "2.0.0"

    def test_prices_count_matches_input(self):
        kwargs = _sample_kwargs()
        witness = generate_witness(**kwargs)
        assert witness["market_snapshot"]["prices_count"] == len(kwargs["prices"])

    def test_missing_required_field_is_rejected(self):
        kwargs = _sample_kwargs()
        del kwargs["prices"]
        with pytest.raises(TypeError, match="prices"):
            generate_witness(**kwargs)

    @pytest.mark.parametrize(
        ("field", "value", "error"),
        [
            ("prices", (65_000.0,), TypeError),
            ("current_price", "64200", TypeError),
            ("fetched_at", True, TypeError),
            ("symbol", 123, TypeError),
        ],
    )
    def test_illegal_types_are_rejected(self, field, value, error):
        with pytest.raises(error):
            generate_witness(**_sample_kwargs(**{field: value}))

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("prices", []),
            ("prices", [65_000.0, float("nan")]),
            ("current_price", -1.0),
            ("current_price", float("inf")),
            ("risk_cap", 1.01),
            ("fetched_at", -1),
            ("signal", "UNKNOWN"),
            ("action", "HOLD"),
            ("order_type", "STOP"),
            ("bb_middle", 70_000.0),
            ("total_equity", (MAX_FIELD_VALUE + 1) / PRICE_SCALE),
        ],
    )
    def test_out_of_range_values_are_rejected(self, field, value):
        with pytest.raises(ValueError):
            generate_witness(**_sample_kwargs(**{field: value}))


class TestFieldElements:
    def test_returns_fixed_non_negative_integer_vector(self):
        elements = witness_to_field_elements(generate_witness(**_sample_kwargs()))
        assert len(elements) == 21
        assert all(isinstance(value, int) and value >= 0 for value in elements)

    def test_numeric_scales_match_contract(self):
        witness = generate_witness(**_sample_kwargs(risk_cap=0.10))
        elements = witness_to_field_elements(witness)
        assert elements[0] == round(64_200.0 * PRICE_SCALE)
        assert elements[9] == round(0.10 * RATIO_SCALE)

    def test_poseidon_digests_are_decoded_little_endian(self):
        witness = generate_witness(**_sample_kwargs())
        elements = witness_to_field_elements(witness)
        expected = int.from_bytes(bytes.fromhex(witness["decision_hash"]), "little")
        assert elements[-2] == expected
        assert elements[-2] <= MAX_FIELD_VALUE

    def test_malformed_digest_is_rejected(self):
        witness = generate_witness(**_sample_kwargs())
        witness["decision_hash"] = "not-a-poseidon-digest"
        with pytest.raises(ValueError, match="32 bytes"):
            witness_to_field_elements(witness)


class TestOrchestratorWitnessIntegration:
    def _make_state(self, signal: str = "BUY"):
        from src.agents.state import BollingerBands, PipelineState, RiskReport

        bands = BollingerBands(
            upper=66_500.0,
            middle=65_000.0,
            lower=63_500.0,
            bandwidth=0.046,
        )
        risk = RiskReport(
            approved=True,
            proposed_notional=64.2,
            max_allowed_notional=1_000.0,
            position_size=0.001,
            stop_loss=62_916.0,
            take_profit=66_768.0,
            reason="ok",
        )
        return PipelineState(
            symbol="BTC/USDT",
            exchange="binance",
            total_equity=10_000.0,
            risk_cap=0.10,
            bb_window=20,
            bb_std=2.0,
            prices=[65_000.0] * 40,
            current_price=64_200.0,
            fetched_at=1_700_000_000_000,
            bands=bands,
            signal=signal,
            signal_reason="test",
            risk=risk,
            final_order=None,
            witness=None,
            errors=[],
        )

    def test_witness_present_when_order_approved(self):
        from src.agents.orchestrator import orchestrator

        result = orchestrator(self._make_state("BUY"))
        assert result["witness"] is not None
        assert result["final_order"] is not None

    def test_witness_hash_embedded_in_order(self):
        from src.agents.orchestrator import orchestrator

        result = orchestrator(self._make_state("BUY"))
        assert (
            result["final_order"]["witness_hash"]
            == result["witness"]["witness_hash"]
        )

    def test_private_reason_text_is_absent_from_receipt_and_public_witness(self):
        from src.agents.orchestrator import orchestrator

        state = self._make_state("BUY")
        private_text = "PRIVATE_REASON_TEXT_MUST_NOT_LEAK"
        state["signal_reason"] = private_text
        result = orchestrator(state)
        assert private_text not in str(result["witness"])
        assert private_text not in str(result["final_order"]["proof_receipt"])

    def test_no_witness_on_hold(self):
        from src.agents.orchestrator import orchestrator

        result = orchestrator(self._make_state("HOLD"))
        assert result["witness"] is None
        assert result["final_order"] is None
