from __future__ import annotations

import json
import os
import re
import math
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ezkl_artifacts import (
    ArtifactStore,
    ArtifactValidationError,
    load_and_validate_manifest,
    resolve_within,
)
from .ezkl_worker_protocol import (
    EzklWorkerRequest,
    EzklWorkerResponse,
    WorkerOperation,
    WorkerStatus,
    file_digest,
)


class EzklWorkerError(RuntimeError):
    def __init__(self, code: str, summary: str, *, metadata=None):
        super().__init__(f"{code}: {summary}")
        self.code = code
        self.summary = summary
        self.metadata = dict(metadata or {})


@dataclass(frozen=True)
class WorkerResult:
    response: EzklWorkerResponse
    proof_hex: str | None = None
    manifest_path: Path | None = None


def _sanitise_stderr(value: str | bytes | None, limit: int = 2048) -> str:
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else (value or "")
    text = re.sub(r"(?i)(api[_-]?key|secret|private[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    text = re.sub(r"(?i)[A-Z]:\\Users\\[^\\\s]+", r"[USER_PATH]", text)
    return text[-limit:]


class EzklWorkerClient:
    def __init__(
        self,
        *,
        artifact_root: str | Path,
        python_executable: str | Path | None = None,
        timeout_seconds: float = 120,
    ):
        self.artifact_root = Path(artifact_root).resolve()
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        configured = python_executable or os.getenv("EZKL_WORKER_PYTHON") or sys.executable
        self.python_executable = Path(configured).resolve()
        if not self.python_executable.is_file():
            raise ValueError("configured EZKL worker interpreter does not exist")
        self.timeout_seconds = float(timeout_seconds)
        if not 0 < self.timeout_seconds <= 3600:
            raise ValueError("invalid worker timeout")

    def health(self) -> WorkerResult:
        return self._execute(WorkerOperation.HEALTH)

    def setup(self, *, prices: list[float], model_version: str, circuit_version: str) -> WorkerResult:
        return self._execute(
            WorkerOperation.SETUP, payload={"prices": validate_prices(prices)},
            model_version=model_version, circuit_version=circuit_version,
        )

    def prove(
        self, *, prices: list[float], manifest_path: str | Path,
        model_version: str, circuit_version: str,
    ) -> WorkerResult:
        manifest = self._validate_manifest(
            manifest_path, model_version, circuit_version,
        )
        return self._execute(
            WorkerOperation.PROVE, payload={"prices": validate_prices(prices)},
            manifest_path=manifest, model_version=model_version,
            circuit_version=circuit_version,
        )

    def verify(
        self, *, proof: bytes, manifest_path: str | Path,
        model_version: str, circuit_version: str,
    ) -> WorkerResult:
        manifest = self._validate_manifest(
            manifest_path, model_version, circuit_version,
        )
        return self._execute(
            WorkerOperation.VERIFY, proof=proof, manifest_path=manifest,
            model_version=model_version, circuit_version=circuit_version,
        )

    def _execute(
        self,
        operation: WorkerOperation,
        *,
        payload: dict[str, Any] | None = None,
        proof: bytes | None = None,
        manifest_path: Path | None = None,
        model_version: str = "bollinger-band-v1",
        circuit_version: str = "ezkl-bb-v1",
    ) -> WorkerResult:
        temp_root = self.artifact_root / ".worker_tmp"
        temp_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="request-", dir=temp_root) as directory:
            root = Path(directory).resolve()
            input_ref = None
            if payload is not None:
                input_ref = root / "input_ref.json"
                input_ref.write_text(json.dumps(payload), encoding="utf-8")
            elif proof is not None:
                input_ref = root / "proof.json"
                input_ref.write_bytes(proof)
            output = root / "output"
            output.mkdir()
            request = EzklWorkerRequest.create(
                request_id=str(uuid.uuid4()), operation=operation,
                model_version=model_version, circuit_version=circuit_version,
                artifact_manifest_path=str(manifest_path) if manifest_path else None,
                input_ref=str(input_ref) if input_ref else None,
                output_directory=str(output),
                timeout_seconds=self.timeout_seconds,
            )
            request_path = root / "request.json"
            response_path = root / "response.json"
            request_path.write_text(request.model_dump_json(indent=2), encoding="utf-8")
            command = [
                str(self.python_executable), "-m", "src.privacy.ezkl_worker",
                "--request", str(request_path), "--response", str(response_path),
            ]
            try:
                worker_env = os.environ.copy()
                worker_env["EZKL_ARTIFACT_ROOT"] = str(self.artifact_root)
                ezkl_repo = self.artifact_root / ".ezkl"
                ezkl_repo.mkdir(exist_ok=True)
                worker_env["EZKL_REPO_PATH"] = str(ezkl_repo)
                completed = subprocess.run(
                    command, shell=False, cwd=str(Path(__file__).resolve().parents[2]),
                    capture_output=True, timeout=self.timeout_seconds,
                    env=worker_env,
                )
            except subprocess.TimeoutExpired as exc:
                raise EzklWorkerError(
                    "EZKL_WORKER_TIMEOUT", "worker exceeded configured timeout",
                    metadata={"stderr": _sanitise_stderr(exc.stderr)},
                ) from None
            stderr = _sanitise_stderr(completed.stderr)
            if not response_path.is_file():
                code = "EZKL_WORKER_PANIC" if completed.returncode == 86 else "EZKL_OUTPUT_MISSING"
                raise EzklWorkerError(
                    code, "worker response is missing",
                    metadata={"returncode": completed.returncode, "stderr": stderr},
                )
            try:
                response = EzklWorkerResponse.model_validate_json(
                    response_path.read_text(encoding="utf-8")
                )
            except Exception:
                raise EzklWorkerError(
                    "EZKL_WORKER_CRASH", "worker response is invalid JSON",
                    metadata={"returncode": completed.returncode, "stderr": stderr},
                ) from None
            if response.request_id != request.request_id:
                raise EzklWorkerError(
                    "EZKL_WORKER_INVALID_REQUEST", "response request ID mismatch",
                )
            if response.status != WorkerStatus.SUCCEEDED:
                raise EzklWorkerError(
                    response.error_code or "EZKL_WORKER_CRASH",
                    response.error_summary or "worker failed",
                    metadata={
                        "returncode": completed.returncode,
                        "stderr": stderr,
                        "exit_classification": response.exit_classification,
                    },
                )
            proof_hex = None
            promoted = None
            if operation in {WorkerOperation.SETUP, WorkerOperation.FULL_PIPELINE}:
                manifest = load_and_validate_manifest(output / "manifest.json")
                promoted = ArtifactStore(self.artifact_root).promote(output, manifest)
                promoted = promoted / "manifest.json"
            if operation in {WorkerOperation.PROVE, WorkerOperation.FULL_PIPELINE}:
                proof_path = resolve_within(root, response.output_artifact_refs["proof.json"], must_exist=True)
                if response.proof_digest != file_digest(proof_path):
                    raise EzklWorkerError("EZKL_ARTIFACT_MISMATCH", "proof digest mismatch")
                proof_hex = proof_path.read_bytes().hex()
            return WorkerResult(response=response, proof_hex=proof_hex, manifest_path=promoted)

    def _validate_manifest(
        self, manifest_path: str | Path,
        model_version: str, circuit_version: str,
    ) -> Path:
        try:
            manifest = resolve_within(
                self.artifact_root, manifest_path, must_exist=True,
            )
            load_and_validate_manifest(
                manifest, expected_model=model_version,
                expected_circuit=circuit_version,
            )
            return manifest
        except (ArtifactValidationError, OSError, ValueError) as exc:
            raise EzklWorkerError(
                "EZKL_ARTIFACT_MISMATCH",
                f"artifact bundle rejected: {type(exc).__name__}",
            ) from None


def validate_prices(prices: list[float]) -> list[float]:
    if not isinstance(prices, list) or len(prices) != 20:
        raise ValueError("EZKL prices must contain exactly 20 values")
    result = []
    for value in prices:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("EZKL prices must be numeric")
        number = float(value)
        if not math.isfinite(number) or not 0 < number <= 1_000_000_000:
            raise ValueError("EZKL price is outside the declared circuit input range")
        result.append(number)
    return result
