from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path

from .ezkl_worker_protocol import ZKArtifactManifest, file_digest


ARTIFACT_FILES = {
    "model.onnx": "onnx_digest",
    "settings.json": "settings_digest",
    "model.compiled": "compiled_circuit_digest",
    "kzg.srs": "srs_digest",
    "pk.key": "pk_digest",
    "vk.key": "vk_digest",
}


class ArtifactValidationError(ValueError):
    pass


def resolve_within(root: str | Path, candidate: str | Path, *, must_exist=False) -> Path:
    root_path = Path(root).resolve()
    path = Path(candidate).resolve()
    if path != root_path and root_path not in path.parents:
        raise ArtifactValidationError("path escapes configured root")
    if must_exist and not path.exists():
        raise ArtifactValidationError("referenced path does not exist")
    return path


def load_and_validate_manifest(
    path: str | Path,
    *,
    expected_circuit: str | None = None,
    expected_model: str | None = None,
) -> ZKArtifactManifest:
    manifest_path = Path(path).resolve()
    manifest = ZKArtifactManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    manifest.verify_digest()
    if expected_circuit and manifest.circuit_version != expected_circuit:
        raise ArtifactValidationError("circuit version mismatch")
    if expected_model and manifest.model_version != expected_model:
        raise ArtifactValidationError("model version mismatch")
    for filename, digest_field in ARTIFACT_FILES.items():
        artifact = manifest_path.parent / filename
        if not artifact.is_file():
            raise ArtifactValidationError(f"missing artifact: {filename}")
        if file_digest(artifact) != getattr(manifest, digest_field):
            raise ArtifactValidationError(f"artifact digest mismatch: {filename}")
    return manifest


class ArtifactStore:
    def __init__(self, root: str | Path, *, lock_ttl_seconds: int = 600):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock_ttl_seconds = lock_ttl_seconds

    def bundle_path(self, circuit_version: str, model_version: str) -> Path:
        for value in (circuit_version, model_version):
            if not value or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for char in value):
                raise ArtifactValidationError("invalid version identifier")
        return self.root / circuit_version / model_version

    def promote(self, staging: str | Path, manifest: ZKArtifactManifest) -> Path:
        staging_path = resolve_within(self.root, staging, must_exist=True)
        manifest_path = staging_path / "manifest.json"
        loaded = load_and_validate_manifest(
            manifest_path,
            expected_circuit=manifest.circuit_version,
            expected_model=manifest.model_version,
        )
        if loaded.manifest_digest != manifest.manifest_digest:
            raise ArtifactValidationError("manifest object mismatch")
        final = self.bundle_path(manifest.circuit_version, manifest.model_version)
        final.parent.mkdir(parents=True, exist_ok=True)
        lock = final.parent / f".{final.name}.lock"
        self._acquire(lock)
        try:
            if final.exists():
                current = load_and_validate_manifest(final / "manifest.json")
                if current.manifest_digest != manifest.manifest_digest:
                    raise ArtifactValidationError("bundle version already exists with different content")
                shutil.rmtree(staging_path)
                return final
            os.replace(staging_path, final)
            return final
        finally:
            lock.unlink(missing_ok=True)

    def _acquire(self, lock: Path) -> None:
        if lock.exists() and time.time() - lock.stat().st_mtime > self.lock_ttl_seconds:
            lock.unlink(missing_ok=True)
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise ArtifactValidationError("artifact bundle is locked") from exc
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "lock_id": str(uuid.uuid4())}, handle)
