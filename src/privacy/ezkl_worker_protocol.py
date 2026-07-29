from __future__ import annotations

import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


PROTOCOL_VERSION = "1.0"


def canonical_digest(value: object) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def file_digest(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class WorkerOperation(str, Enum):
    HEALTH = "HEALTH"
    SETUP = "SETUP"
    PROVE = "PROVE"
    VERIFY = "VERIFY"
    FULL_PIPELINE = "FULL_PIPELINE"


class WorkerStatus(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class EzklWorkerRequest(BaseModel):
    schema_version: Literal["1.0"] = PROTOCOL_VERSION
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    operation: WorkerOperation
    model_version: str = Field(min_length=1, max_length=128)
    circuit_version: str = Field(min_length=1, max_length=128)
    artifact_manifest_path: str | None = None
    input_ref: str | None = None
    output_directory: str
    timeout_seconds: float = Field(gt=0, le=3600)
    request_digest: str

    @field_validator("request_digest")
    @classmethod
    def digest_shape(cls, value: str) -> str:
        if len(value) != 64:
            raise ValueError("request_digest must be sha256 hex")
        bytes.fromhex(value)
        return value

    def digest_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"request_digest"})

    def verify_digest(self) -> None:
        if canonical_digest(self.digest_payload()) != self.request_digest:
            raise ValueError("request digest mismatch")

    @classmethod
    def create(cls, **values: Any) -> "EzklWorkerRequest":
        candidate = cls.model_validate({
            "schema_version": PROTOCOL_VERSION,
            **values,
            "request_digest": "0" * 64,
        })
        return candidate.model_copy(update={
            "request_digest": canonical_digest(candidate.digest_payload())
        })


class EzklWorkerResponse(BaseModel):
    schema_version: Literal["1.0"] = PROTOCOL_VERSION
    request_id: str
    status: WorkerStatus
    operation: WorkerOperation
    started_at: str
    completed_at: str
    exit_classification: str
    output_artifact_refs: dict[str, str] = Field(default_factory=dict)
    proof_digest: str | None = None
    verification_result: bool | None = None
    error_code: str | None = None
    error_summary: str | None = None
    worker_environment_digest: str
    step_results: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def status_consistency(self):
        if self.status == WorkerStatus.FAILED and not self.error_code:
            raise ValueError("failed response requires error_code")
        return self


class ZKArtifactManifest(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    artifact_kind: Literal["real_ezkl"] = "real_ezkl"
    artifact_bundle_id: str
    circuit_version: str
    model_version: str
    onnx_digest: str
    settings_digest: str
    compiled_circuit_digest: str
    srs_digest: str
    pk_digest: str
    vk_digest: str
    input_shape: list[int]
    public_input_schema_version: str
    witness_poseidon_version: str
    ezkl_version: str
    python_version: str
    pytorch_version: str
    onnx_version: str
    platform: str
    curve_backend: str
    scale_parameters: dict[str, Any]
    logrows: int
    calibration_config: dict[str, Any]
    created_at: str
    generator_code_commit: str
    manifest_digest: str

    def digest_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"manifest_digest"})

    def verify_digest(self) -> None:
        if canonical_digest(self.digest_payload()) != self.manifest_digest:
            raise ValueError("manifest digest mismatch")

    @classmethod
    def create(cls, **values: Any) -> "ZKArtifactManifest":
        candidate = cls.model_validate({
            **values, "manifest_digest": "0" * 64,
        })
        return candidate.model_copy(update={
            "manifest_digest": canonical_digest(candidate.digest_payload())
        })


def environment_digest() -> str:
    return canonical_digest({
        "python": sys.version,
        "platform": platform.platform(),
        "executable_name": Path(sys.executable).name,
    })


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
