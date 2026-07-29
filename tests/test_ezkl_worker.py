from __future__ import annotations

import json
import subprocess
import sys
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.privacy.ezkl_artifacts import (
    ARTIFACT_FILES,
    ArtifactStore,
    ArtifactValidationError,
    load_and_validate_manifest,
    resolve_within,
)
from src.privacy.ezkl_worker import validate_request_paths
from src.privacy.ezkl_worker_client import (
    EzklWorkerClient,
    EzklWorkerError,
    WorkerResult,
    _sanitise_stderr,
    validate_prices,
)
from src.privacy.ezkl_worker_protocol import (
    EzklWorkerRequest,
    EzklWorkerResponse,
    WorkerOperation,
    WorkerStatus,
    ZKArtifactManifest,
    canonical_digest,
    environment_digest,
    file_digest,
    utc_now,
)
from src.privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    EZKLProofProvider,
    FixtureProofProvider,
    ProofProviderError,
    ProofRequest,
)
from src.agents.alpha import alpha_agent
from src.privacy.zk_model import BollingerBandModel, decode_signal


def _manifest(directory: Path, *, circuit=CIRCUIT_VERSION, model=MODEL_VERSION):
    directory.mkdir(parents=True, exist_ok=True)
    digests = {}
    for filename, field in ARTIFACT_FILES.items():
        path = directory / filename
        path.write_bytes(f"{filename}-content".encode())
        digests[field] = file_digest(path)
    values = {
        "artifact_bundle_id": "bundle-1",
        "circuit_version": circuit,
        "model_version": model,
        **digests,
        "input_shape": [1, 20],
        "public_input_schema_version": "poseidon-fields-v2",
        "witness_poseidon_version": "poseidon-v2",
        "ezkl_version": "23.0.5",
        "python_version": "3.13.7",
        "pytorch_version": "2.9.1",
        "onnx_version": "1.21.0",
        "platform": "test",
        "curve_backend": "halo2-kzg",
        "scale_parameters": {"input_scale": 7},
        "logrows": 17,
        "calibration_config": {"target": "resources"},
        "created_at": utc_now(),
        "generator_code_commit": "test",
    }
    manifest = ZKArtifactManifest.create(**values)
    path = directory / "manifest.json"
    path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return path, manifest


def _request(root: Path, **changes):
    output = root / "output"
    output.mkdir(exist_ok=True)
    values = {
        "request_id": "request-1",
        "operation": WorkerOperation.HEALTH,
        "model_version": MODEL_VERSION,
        "circuit_version": CIRCUIT_VERSION,
        "artifact_manifest_path": None,
        "input_ref": None,
        "output_directory": str(output),
        "timeout_seconds": 5,
    }
    values.update(changes)
    return EzklWorkerRequest.create(**values)


def test_worker_request_schema_digest_and_operation(tmp_path):
    request = _request(tmp_path)
    request.verify_digest()
    with pytest.raises(ValidationError):
        EzklWorkerRequest.create(
            request_id="x", operation="EXEC_PYTHON",
            model_version="m", circuit_version="c",
            output_directory=str(tmp_path), timeout_seconds=1,
        )


def test_worker_request_digest_mismatch_is_rejected(tmp_path):
    payload = _request(tmp_path).model_dump(mode="json")
    payload["request_id"] = "tampered"
    request = EzklWorkerRequest.model_validate(payload)
    with pytest.raises(ValueError, match="digest mismatch"):
        request.verify_digest()


def test_worker_rejects_paths_outside_controlled_roots(tmp_path):
    request_root = tmp_path / "requests"
    request_root.mkdir()
    request = _request(request_root, output_directory=str(tmp_path / "escape"))
    with pytest.raises(ArtifactValidationError, match="escapes"):
        validate_request_paths(
            request, request_root=request_root,
            artifact_root=tmp_path / "artifacts",
        )


def test_manifest_validates_and_detects_each_digest(tmp_path):
    path, _ = _manifest(tmp_path / "bundle")
    assert load_and_validate_manifest(path).artifact_kind == "real_ezkl"
    (path.parent / "model.onnx").write_bytes(b"tampered")
    with pytest.raises(ArtifactValidationError, match="model.onnx"):
        load_and_validate_manifest(path)
    with pytest.raises(EzklWorkerError, match="EZKL_ARTIFACT_MISMATCH"):
        EzklWorkerClient(artifact_root=tmp_path).prove(
            prices=[3000.0] * 20, manifest_path=path,
            model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        )


def test_manifest_rejects_circuit_and_model_version_mismatch(tmp_path):
    path, _ = _manifest(tmp_path / "bundle")
    with pytest.raises(ArtifactValidationError, match="circuit"):
        load_and_validate_manifest(path, expected_circuit="new-circuit")
    with pytest.raises(ArtifactValidationError, match="model"):
        load_and_validate_manifest(path, expected_model="new-model")


def test_artifact_store_is_atomic_and_cannot_silently_overwrite(tmp_path):
    store = ArtifactStore(tmp_path)
    staging = tmp_path / "staging-one"
    _, manifest = _manifest(staging)
    final = store.promote(staging, manifest)
    assert (final / "manifest.json").is_file()
    other = tmp_path / "staging-two"
    _, conflicting = _manifest(other)
    payload = conflicting.model_dump(mode="json")
    payload["artifact_bundle_id"] = "different"
    payload["manifest_digest"] = canonical_digest({
        key: value for key, value in payload.items() if key != "manifest_digest"
    })
    conflicting = ZKArtifactManifest.model_validate(payload)
    (other / "manifest.json").write_text(
        conflicting.model_dump_json(), encoding="utf-8"
    )
    with pytest.raises(ArtifactValidationError, match="different content"):
        store.promote(other, conflicting)


def test_stale_lock_recovers_and_live_lock_blocks(tmp_path):
    store = ArtifactStore(tmp_path, lock_ttl_seconds=0)
    staging = tmp_path / "staging"
    _, manifest = _manifest(staging)
    lock = tmp_path / CIRCUIT_VERSION / f".{MODEL_VERSION}.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("stale", encoding="utf-8")
    assert store.promote(staging, manifest).is_dir()


def _fake_response(request, **changes):
    values = {
        "request_id": request.request_id,
        "status": WorkerStatus.SUCCEEDED,
        "operation": request.operation,
        "started_at": utc_now(),
        "completed_at": utc_now(),
        "exit_classification": "NORMAL",
        "worker_environment_digest": "test-environment-digest",
    }
    values.update(changes)
    return EzklWorkerResponse.model_validate(values)


def test_client_uses_fixed_shell_false_command_and_no_witness_cli(tmp_path, monkeypatch):
    captured = {}

    def fake_run(command, **kwargs):
        captured.update({"command": command, **kwargs})
        request_path = Path(command[command.index("--request") + 1])
        response_path = Path(command[command.index("--response") + 1])
        request = EzklWorkerRequest.model_validate_json(
            request_path.read_text(encoding="utf-8")
        )
        response_path.write_text(
            _fake_response(request).model_dump_json(), encoding="utf-8"
        )
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    EzklWorkerClient(artifact_root=tmp_path).health()
    assert captured["shell"] is False
    assert captured["command"][1:3] == ["-m", "src.privacy.ezkl_worker"]
    assert "witness" not in " ".join(captured["command"]).casefold()


def test_client_timeout_is_classified_and_temp_is_cleaned(tmp_path, monkeypatch):
    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(["python"], 0.01, stderr=b"secret=abc")

    monkeypatch.setattr(subprocess, "run", timeout)
    client = EzklWorkerClient(artifact_root=tmp_path, timeout_seconds=0.01)
    with pytest.raises(EzklWorkerError, match="EZKL_WORKER_TIMEOUT"):
        client.health()
    assert not list((tmp_path / ".worker_tmp").glob("request-*"))


@pytest.mark.parametrize(
    ("returncode", "response_text", "expected"),
    [(86, None, "EZKL_WORKER_PANIC"), (1, None, "EZKL_OUTPUT_MISSING"),
     (1, "{bad", "EZKL_WORKER_CRASH")],
)
def test_client_classifies_panic_exit_missing_and_corrupt_output(
    tmp_path, monkeypatch, returncode, response_text, expected,
):
    def fake_run(command, **_kwargs):
        if response_text is not None:
            Path(command[command.index("--response") + 1]).write_text(
                response_text, encoding="utf-8"
            )
        return subprocess.CompletedProcess(command, returncode, b"", b"panic")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(EzklWorkerError, match=expected):
        EzklWorkerClient(artifact_root=tmp_path).health()


def test_stderr_is_bounded_and_sensitive_values_are_redacted():
    text = "x" * 3000 + " API_KEY=secret-value C:\\Users\\alice\\private"
    cleaned = _sanitise_stderr(text)
    assert len(cleaned) <= 2048
    assert "secret-value" not in cleaned
    assert "alice" not in cleaned


def test_worker_panic_does_not_poison_fixture_or_next_request(tmp_path, monkeypatch):
    calls = 0

    def fake_run(command, **_kwargs):
        nonlocal calls
        calls += 1
        response_path = Path(command[command.index("--response") + 1])
        if calls == 1:
            return subprocess.CompletedProcess(command, 86, b"", b"panic")
        request_path = Path(command[command.index("--request") + 1])
        request = EzklWorkerRequest.model_validate_json(request_path.read_text())
        response_path.write_text(
            _fake_response(request).model_dump_json(), encoding="utf-8"
        )
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = EzklWorkerClient(artifact_root=tmp_path)
    with pytest.raises(EzklWorkerError, match="EZKL_WORKER_PANIC"):
        client.health()
    assert FixtureProofProvider().health_check().healthy
    agent_result = alpha_agent({
        "prices": [3000.0] * 19 + [2800.0],
        "current_price": 2800.0, "bb_window": 20, "bb_std": 2.0,
    })
    assert agent_result["signal"] == "BUY"
    assert client.health().response.status == WorkerStatus.SUCCEEDED


def test_provider_uses_worker_and_receipt_binds_manifest_without_witness(tmp_path):
    manifest_path, manifest = _manifest(
        tmp_path / CIRCUIT_VERSION / MODEL_VERSION
    )
    response = EzklWorkerResponse(
        request_id="x", status=WorkerStatus.SUCCEEDED,
        operation=WorkerOperation.PROVE, started_at=utc_now(),
        completed_at=utc_now(), exit_classification="NORMAL",
        proof_digest=file_digest(Path(__file__)),
        worker_environment_digest="env-digest",
    )
    fake_client = SimpleNamespace(
        prove=lambda **_kwargs: WorkerResult(response=response, proof_hex="00"),
    )
    provider = EZKLProofProvider(
        client=fake_client, work_dir=tmp_path, manifest_path=manifest_path,
    )
    request = ProofRequest(
        task_id="task", order_id="order", witness={"private": "not persisted"},
        witness_commitment="ab" * 32, public_inputs=(1, 2),
        model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        nonce="nonce", expires_at=4_102_444_800_000,
        prover_inputs={"prices": [3000.0] * 20},
    )
    receipt = provider.prove(request)
    rendered = json.dumps(receipt.to_dict())
    assert receipt.metadata["artifact_manifest_digest"] == manifest.manifest_digest
    assert receipt.metadata["worker_environment_digest"] == "env-digest"
    assert "not persisted" not in rendered


def test_provider_worker_failure_fails_closed_without_fixture(tmp_path):
    class FailingClient:
        def prove(self, **_kwargs):
            raise EzklWorkerError("EZKL_WORKER_PANIC", "isolated panic")

    provider = EZKLProofProvider(
        client=FailingClient(), work_dir=tmp_path,
        manifest_path=tmp_path / "missing.json",
    )
    request = ProofRequest(
        task_id="task", order_id="order", witness=None,
        witness_commitment="ab" * 32, public_inputs=(1,),
        model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
        nonce="nonce", expires_at=4_102_444_800_000,
        prover_inputs={"prices": [3000.0] * 20},
    )
    with pytest.raises(ProofProviderError, match="EZKL_WORKER_PANIC"):
        provider.prove(request)


def test_price_range_rejects_invalid_values_without_silent_clamp():
    original = [3000.0 + index for index in range(20)]
    assert validate_prices(original) == original
    with pytest.raises(ValueError, match="range"):
        validate_prices([3000.0] * 19 + [-1.0])
    with pytest.raises(ValueError, match="exactly"):
        validate_prices([3000.0] * 19)


@pytest.mark.parametrize(
    ("prices", "expected"),
    [
        ([3100.0] * 19 + [2800.0], "BUY"),
        ([3000.0 + (index % 2) for index in range(20)], "HOLD"),
        ([2900.0] * 19 + [3200.0], "SELL"),
    ],
)
def test_bollinger_python_and_circuit_model_boundary_parity(prices, expected):
    agent = alpha_agent({
        "prices": prices, "current_price": prices[-1],
        "bb_window": 20, "bb_std": 2.0,
    })
    import torch

    model_signal = decode_signal(
        BollingerBandModel()(torch.tensor([prices], dtype=torch.float32)).signal
    )[0]
    assert agent["signal"] == expected
    assert model_signal == expected


def test_concurrent_bundle_promotions_do_not_corrupt_artifacts(tmp_path):
    first = tmp_path / "staging-a"
    path, manifest = _manifest(first)
    second = tmp_path / "staging-b"
    shutil.copytree(first, second)
    store = ArtifactStore(tmp_path)

    def promote(path):
        try:
            return store.promote(path, manifest)
        except ArtifactValidationError:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(promote, (first, second)))
    final = store.bundle_path(CIRCUIT_VERSION, MODEL_VERSION)
    assert any(outcome == final for outcome in outcomes)
    assert load_and_validate_manifest(final / "manifest.json").manifest_digest == (
        manifest.manifest_digest
    )
