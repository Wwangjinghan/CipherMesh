from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Any, Callable

from .ezkl_artifacts import ARTIFACT_FILES, load_and_validate_manifest, resolve_within
from .ezkl_worker_protocol import (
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


def _step(name: str, callback: Callable[[], Any], results: list[dict[str, Any]]):
    started = utc_now()
    try:
        value = callback()
    except BaseException:
        results.append({
            "step": name, "started_at": started, "completed_at": utc_now(),
            "status": "FAILED",
        })
        raise
    results.append({
        "step": name, "started_at": started, "completed_at": utc_now(),
        "status": "SUCCEEDED",
    })
    return value


def _is_pyo3_panic(exc: BaseException) -> bool:
    return (
        type(exc).__module__ == "pyo3_runtime"
        and type(exc).__name__ == "PanicException"
    )


def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], shell=False, capture_output=True,
            text=True, check=True, timeout=5,
        ).stdout.strip()
    except Exception:
        return "unknown"


def _manifest(manager, request: EzklWorkerRequest) -> ZKArtifactManifest:
    import ezkl
    import onnx
    import torch

    settings = json.loads(manager.settings_path.read_text(encoding="utf-8"))
    run_args = settings.get("run_args", {})
    values = {
        "artifact_bundle_id": canonical_digest({
            "circuit": request.circuit_version,
            "model": request.model_version,
            "onnx": file_digest(manager.onnx_path),
            "settings": file_digest(manager.settings_path),
        }),
        "circuit_version": request.circuit_version,
        "model_version": request.model_version,
        "onnx_digest": file_digest(manager.onnx_path),
        "settings_digest": file_digest(manager.settings_path),
        "compiled_circuit_digest": file_digest(manager.compiled_path),
        "srs_digest": file_digest(manager.srs_path),
        "pk_digest": file_digest(manager.pk_path),
        "vk_digest": file_digest(manager.vk_path),
        "input_shape": [1, manager.window_size],
        "public_input_schema_version": "poseidon-fields-v2",
        "witness_poseidon_version": "poseidon-v2",
        "ezkl_version": getattr(ezkl, "__version__", "unknown"),
        "python_version": platform.python_version(),
        "pytorch_version": torch.__version__,
        "onnx_version": onnx.__version__,
        "platform": platform.platform(),
        "curve_backend": "halo2-kzg",
        "scale_parameters": {
            key: run_args.get(key)
            for key in ("input_scale", "param_scale", "scale_rebase_multiplier")
        },
        "logrows": int(run_args.get("logrows") or settings.get("logrows") or 0),
        "calibration_config": {"target": "resources", "normalizer": 1000.0},
        "created_at": utc_now(),
        "generator_code_commit": _git_commit(),
    }
    return ZKArtifactManifest.create(**values)


def execute_request(request: EzklWorkerRequest) -> EzklWorkerResponse:
    request.verify_digest()
    started = utc_now()
    output = Path(request.output_directory).resolve()
    output.mkdir(parents=True, exist_ok=True)
    steps: list[dict[str, Any]] = []
    refs: dict[str, str] = {}
    proof_digest = None
    verification = None

    if request.operation == WorkerOperation.HEALTH:
        _step("health", lambda: __import__("ezkl"), steps)
    elif request.operation in {WorkerOperation.SETUP, WorkerOperation.FULL_PIPELINE}:
        from .ezkl_manager import EzklManager

        payload = {}
        if request.input_ref:
            input_path = Path(request.input_ref).resolve()
            payload = json.loads(input_path.read_text(encoding="utf-8"))
        prices = payload.get("prices")
        manager = EzklManager(work_dir=output)
        _step("export_onnx", manager.export_onnx, steps)
        _step(
            "generate_settings",
            lambda: manager.generate_ezkl_settings(
                calibration_prices=prices, calibrate=False,
            ),
            steps,
        )
        _step(
            "calibrate_settings",
            lambda: manager.calibrate_ezkl_settings(
                calibration_prices=prices,
            ),
            steps,
        )
        _step("compile_circuit", manager.compile_circuit, steps)
        _step("get_srs", manager.generate_srs, steps)
        _step("setup", manager.setup_keys, steps)
        manifest = _manifest(manager, request)
        (output / "manifest.json").write_text(
            manifest.model_dump_json(indent=2), encoding="utf-8"
        )
        refs = {
            name: str(output / name)
            for name in [*ARTIFACT_FILES, "manifest.json"]
        }
        if request.operation == WorkerOperation.FULL_PIPELINE:
            if not prices:
                raise ValueError("FULL_PIPELINE requires prices input")
            _step("generate_witness", lambda: manager.generate_witness(prices), steps)
            proof = _step("prove", manager.prove_witness, steps)
            verification = bool(_step("verify", manager.verify_proof, steps))
            proof_digest = file_digest(proof)
            refs["proof.json"] = str(proof)
            manager.witness_path.unlink(missing_ok=True)
            (output / "input.json").unlink(missing_ok=True)
    elif request.operation == WorkerOperation.PROVE:
        if not request.artifact_manifest_path or not request.input_ref:
            raise ValueError("PROVE requires manifest and input_ref")
        manifest_path = Path(request.artifact_manifest_path).resolve()
        load_and_validate_manifest(
            manifest_path,
            expected_circuit=request.circuit_version,
            expected_model=request.model_version,
        )
        payload = json.loads(Path(request.input_ref).read_text(encoding="utf-8"))
        prices = payload.get("prices")
        if not isinstance(prices, list):
            raise ValueError("prices input missing")
        from .ezkl_manager import EzklManager

        bundle = manifest_path.parent
        manager = EzklManager(work_dir=output)
        for filename in ARTIFACT_FILES:
            Path(output / filename).write_bytes((bundle / filename).read_bytes())
        _step("generate_witness", lambda: manager.generate_witness(prices), steps)
        proof = _step("prove", manager.prove_witness, steps)
        proof_digest = file_digest(proof)
        refs["proof.json"] = str(proof)
        manager.witness_path.unlink(missing_ok=True)
        (output / "input.json").unlink(missing_ok=True)
    elif request.operation == WorkerOperation.VERIFY:
        if not request.artifact_manifest_path or not request.input_ref:
            raise ValueError("VERIFY requires manifest and proof reference")
        manifest_path = Path(request.artifact_manifest_path).resolve()
        load_and_validate_manifest(
            manifest_path,
            expected_circuit=request.circuit_version,
            expected_model=request.model_version,
        )
        import ezkl

        bundle = manifest_path.parent
        verification = bool(_step(
            "verify",
            lambda: ezkl.verify(
                proof_path=str(Path(request.input_ref).resolve()),
                settings_path=str(bundle / "settings.json"),
                vk_path=str(bundle / "vk.key"),
                srs_path=str(bundle / "kzg.srs"),
            ),
            steps,
        ))
    return EzklWorkerResponse(
        request_id=request.request_id,
        status=WorkerStatus.SUCCEEDED,
        operation=request.operation,
        started_at=started,
        completed_at=utc_now(),
        exit_classification="NORMAL",
        output_artifact_refs=refs,
        proof_digest=proof_digest,
        verification_result=verification,
        worker_environment_digest=environment_digest(),
        step_results=steps,
    )


def validate_request_paths(
    request: EzklWorkerRequest,
    *,
    request_root: str | Path,
    artifact_root: str | Path,
) -> None:
    resolve_within(request_root, request.output_directory)
    if request.input_ref:
        resolve_within(request_root, request.input_ref, must_exist=True)
    if request.artifact_manifest_path:
        resolve_within(
            artifact_root, request.artifact_manifest_path, must_exist=True,
        )


def _failed_response(
    request: EzklWorkerRequest,
    started: str,
    code: str,
    classification: str,
    exc: BaseException,
) -> EzklWorkerResponse:
    summary = f"{type(exc).__name__}: {str(exc)}"[:512]
    return EzklWorkerResponse(
        request_id=request.request_id,
        status=WorkerStatus.FAILED,
        operation=request.operation,
        started_at=started,
        completed_at=utc_now(),
        exit_classification=classification,
        error_code=code,
        error_summary=summary,
        worker_environment_digest=environment_digest(),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--response", required=True)
    args = parser.parse_args(argv)
    started = utc_now()
    try:
        request = EzklWorkerRequest.model_validate_json(
            Path(args.request).read_text(encoding="utf-8")
        )
        validate_request_paths(
            request,
            request_root=Path(args.request).resolve().parent,
            artifact_root=os.getenv(
                "EZKL_ARTIFACT_ROOT",
                str(Path(args.request).resolve().parents[1]),
            ),
        )
        response = execute_request(request)
        exit_code = 0
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:
        try:
            request
        except UnboundLocalError:
            return 64
        panic = _is_pyo3_panic(exc)
        invalid_request = isinstance(exc, (ValueError, TypeError))
        operation_code = {
            WorkerOperation.SETUP: "EZKL_SETUP_FAILED",
            WorkerOperation.FULL_PIPELINE: "EZKL_SETUP_FAILED",
            WorkerOperation.PROVE: "EZKL_PROVE_FAILED",
            WorkerOperation.VERIFY: "EZKL_VERIFY_FAILED",
        }.get(request.operation, "EZKL_WORKER_CRASH")
        response = _failed_response(
            request, started,
            (
                "EZKL_WORKER_PANIC" if panic
                else "EZKL_WORKER_INVALID_REQUEST" if invalid_request
                else operation_code
            ),
            (
                "PYO3_PANIC" if panic
                else "INVALID_REQUEST" if invalid_request
                else "PYTHON_EXCEPTION"
            ),
            exc,
        )
        exit_code = 86 if panic else 1
    Path(args.response).write_text(
        response.model_dump_json(indent=2), encoding="utf-8"
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
