"""
Stable proof-provider boundary for CipherMesh.

Business layers depend on the contracts in this module, never on EZKL, PyO3,
or Rust exception types.  The fixture provider is deterministic and binds every
security-relevant receipt field; it is intentionally not a production proof.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, TypeVar

logger = logging.getLogger(__name__)

MODEL_VERSION = "bollinger-band-v1"
CIRCUIT_VERSION = "ezkl-bb-v1"
_FIXTURE_KEY = "ciphermesh-fixture-proof-v1-not-for-production"
_MOCK_PREFIX = "mock-proof-not-secure:"
_T = TypeVar("_T")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _require_identifier(name: str, value: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value or len(value) > 256:
        raise ValueError(f"{name} must contain 1 to 256 characters")


def _require_commitment(value: str) -> None:
    _require_identifier("witness_commitment", value)
    if len(value) != 64:
        raise ValueError("witness_commitment must be a 32-byte hex digest")
    try:
        bytes.fromhex(value)
    except ValueError as exc:
        raise ValueError("witness_commitment must be hexadecimal") from exc


@dataclass(frozen=True, slots=True)
class ProofRequest:
    task_id: str
    order_id: str
    witness: Mapping[str, Any] | None
    witness_commitment: str
    public_inputs: tuple[int, ...]
    model_version: str
    circuit_version: str
    nonce: str
    expires_at: int
    prover_inputs: Mapping[str, Any] = field(
        default_factory=dict,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        for name in (
            "task_id",
            "order_id",
            "model_version",
            "circuit_version",
            "nonce",
        ):
            _require_identifier(name, getattr(self, name))
        _require_commitment(self.witness_commitment)
        if (
            isinstance(self.expires_at, bool)
            or not isinstance(self.expires_at, int)
            or self.expires_at <= 0
        ):
            raise ValueError("expires_at must be a positive Unix timestamp in ms")
        if not isinstance(self.public_inputs, tuple):
            raise TypeError("public_inputs must be a tuple")
        if not self.public_inputs or not all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in self.public_inputs
        ):
            raise ValueError("public_inputs must contain non-negative integers")


@dataclass(frozen=True, slots=True)
class ProofReceipt:
    provider: str
    proof: str | None
    proof_ref: str | None
    public_inputs: tuple[int, ...]
    witness_commitment: str
    model_version: str
    circuit_version: str
    task_id: str
    order_id: str
    nonce: str
    created_at: int
    expires_at: int
    proof_digest: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "provider",
            "model_version",
            "circuit_version",
            "task_id",
            "order_id",
            "nonce",
        ):
            _require_identifier(name, getattr(self, name))
        _require_commitment(self.witness_commitment)
        if self.proof is not None and not isinstance(self.proof, str):
            raise TypeError("proof must be a string or None")
        if self.proof_ref is not None and not isinstance(self.proof_ref, str):
            raise TypeError("proof_ref must be a string or None")
        if not isinstance(self.public_inputs, tuple) or not all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in self.public_inputs
        ):
            raise ValueError("receipt public_inputs must be non-negative integers")
        if (
            isinstance(self.created_at, bool)
            or not isinstance(self.created_at, int)
            or isinstance(self.expires_at, bool)
            or not isinstance(self.expires_at, int)
        ):
            raise TypeError("receipt timestamps must be integers")
        if not isinstance(self.proof_digest, str):
            raise TypeError("proof_digest must be a string")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["public_inputs"] = list(self.public_inputs)
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ProofReceipt":
        required = {
            "provider",
            "proof",
            "proof_ref",
            "public_inputs",
            "witness_commitment",
            "model_version",
            "circuit_version",
            "task_id",
            "order_id",
            "nonce",
            "created_at",
            "expires_at",
            "proof_digest",
        }
        missing = required - set(payload)
        if missing:
            raise ValueError(f"proof receipt missing fields: {sorted(missing)}")
        return cls(
            provider=str(payload["provider"]),
            proof=payload["proof"],
            proof_ref=payload["proof_ref"],
            public_inputs=tuple(payload["public_inputs"]),
            witness_commitment=str(payload["witness_commitment"]),
            model_version=str(payload["model_version"]),
            circuit_version=str(payload["circuit_version"]),
            task_id=str(payload["task_id"]),
            order_id=str(payload["order_id"]),
            nonce=str(payload["nonce"]),
            created_at=int(payload["created_at"]),
            expires_at=int(payload["expires_at"]),
            proof_digest=str(payload["proof_digest"]),
            metadata=dict(payload.get("metadata", {})),
        )

    def proof_payload(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "public_inputs": list(self.public_inputs),
            "witness_commitment": self.witness_commitment,
            "model_version": self.model_version,
            "circuit_version": self.circuit_version,
            "task_id": self.task_id,
            "order_id": self.order_id,
            "nonce": self.nonce,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }


@dataclass(frozen=True, slots=True)
class VerificationContext:
    task_id: str
    order_id: str
    witness_commitment: str
    public_inputs: tuple[int, ...]
    model_version: str
    circuit_version: str
    nonce: str
    expires_at: int
    now_ms: int | None = None

    @classmethod
    def from_request(
        cls,
        request: ProofRequest,
        *,
        now_ms: int | None = None,
    ) -> "VerificationContext":
        return cls(
            task_id=request.task_id,
            order_id=request.order_id,
            witness_commitment=request.witness_commitment,
            public_inputs=request.public_inputs,
            model_version=request.model_version,
            circuit_version=request.circuit_version,
            nonce=request.nonce,
            expires_at=request.expires_at,
            now_ms=now_ms,
        )


@dataclass(frozen=True, slots=True)
class VerificationResult:
    valid: bool
    provider: str
    error_code: str | None
    error_message: str | None
    verified_at: int
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    provider: str
    healthy: bool
    status: str
    checked_at: int
    metadata: Mapping[str, Any] = field(default_factory=dict)


class ProofProvider(Protocol):
    name: str

    def prove(self, request: ProofRequest) -> ProofReceipt:
        ...

    def verify(
        self,
        receipt: ProofReceipt,
        expected: VerificationContext,
    ) -> VerificationResult:
        ...

    def health_check(self) -> ProviderHealth:
        ...


class ProofProviderError(RuntimeError):
    def __init__(
        self,
        *,
        provider: str,
        error_code: str,
        error_message: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(f"{provider}:{error_code}: {error_message}")
        self.provider = provider
        self.error_code = error_code
        self.error_message = error_message
        self.metadata = dict(metadata or {})


class ProviderConfigurationError(ProofProviderError):
    pass


def _is_pyo3_panic(exc: BaseException) -> bool:
    exc_type = type(exc)
    return (
        exc_type.__module__ == "pyo3_runtime"
        and exc_type.__name__ == "PanicException"
    )


def _call_ezkl(operation: str, callback: Callable[[], _T]) -> _T:
    """
    Translate EZKL failures without swallowing process-control exceptions.

    PyO3's PanicException directly inherits BaseException in the installed
    runtime.  The narrow second branch handles only that exact runtime type;
    KeyboardInterrupt, SystemExit, GeneratorExit, and unknown BaseExceptions
    are re-raised unchanged.
    """
    try:
        return callback()
    except Exception as exc:
        raise ProofProviderError(
            provider="ezkl",
            error_code="EZKL_BACKEND_ERROR",
            error_message=f"{operation} failed",
            metadata={
                "operation": operation,
                "cause_type": f"{type(exc).__module__}.{type(exc).__name__}",
                "cause": str(exc),
            },
        ) from exc
    except BaseException as exc:
        if not _is_pyo3_panic(exc):
            raise
        raise ProofProviderError(
            provider="ezkl",
            error_code="EZKL_PANIC",
            error_message=(
                f"{operation} triggered a PyO3 Rust panic; the current process "
                "must be treated as unsafe"
            ),
            metadata={
                "operation": operation,
                "cause_type": "pyo3_runtime.PanicException",
                "process_reusable": False,
            },
        ) from None


def _proof_digest(proof: str | None) -> str:
    return _sha256_text(proof or "")


def _invalid_result(
    provider: str,
    code: str,
    message: str,
    *,
    verified_at: int,
    metadata: Mapping[str, Any] | None = None,
) -> VerificationResult:
    return VerificationResult(
        valid=False,
        provider=provider,
        error_code=code,
        error_message=message,
        verified_at=verified_at,
        metadata=dict(metadata or {}),
    )


class _BoundProvider:
    name: str

    def __init__(self) -> None:
        self._verified_nonces: set[tuple[str, str]] = set()

    def _check_binding(
        self,
        receipt: ProofReceipt,
        expected: VerificationContext,
    ) -> VerificationResult | None:
        now = expected.now_ms if expected.now_ms is not None else _now_ms()
        if receipt.provider != self.name:
            return _invalid_result(
                self.name, "PROVIDER_MISMATCH", "receipt provider mismatch",
                verified_at=now,
            )
        if not receipt.proof:
            return _invalid_result(
                self.name, "PROOF_MISSING", "proof content is required",
                verified_at=now,
            )
        if receipt.proof_digest != _proof_digest(receipt.proof):
            return _invalid_result(
                self.name, "PROOF_DIGEST_MISMATCH", "proof digest mismatch",
                verified_at=now,
            )
        fields = (
            "task_id",
            "order_id",
            "witness_commitment",
            "public_inputs",
            "model_version",
            "circuit_version",
            "nonce",
            "expires_at",
        )
        for name in fields:
            if getattr(receipt, name) != getattr(expected, name):
                return _invalid_result(
                    self.name,
                    f"{name.upper()}_MISMATCH",
                    f"{name} does not match the verification context",
                    verified_at=now,
                )
        if receipt.created_at >= receipt.expires_at:
            return _invalid_result(
                self.name, "INVALID_LIFETIME", "receipt lifetime is invalid",
                verified_at=now,
            )
        if now >= receipt.expires_at:
            return _invalid_result(
                self.name, "PROOF_EXPIRED", "proof receipt has expired",
                verified_at=now,
            )
        if (receipt.task_id, receipt.nonce) in self._verified_nonces:
            return _invalid_result(
                self.name, "NONCE_REPLAY", "nonce has already been verified",
                verified_at=now,
            )
        return None

    def _mark_verified(self, receipt: ProofReceipt) -> None:
        self._verified_nonces.add((receipt.task_id, receipt.nonce))


class FixtureProofProvider(_BoundProvider):
    name = "fixture"

    def __init__(self, fixture_dir: str | Path | None = None) -> None:
        super().__init__()
        self.fixture_dir = Path(
            fixture_dir or Path(__file__).with_name("fixtures")
        )

    @staticmethod
    def _fixture_proof(payload: Mapping[str, Any]) -> str:
        return _sha256_text(f"{_FIXTURE_KEY}|{_canonical_json(payload)}")

    def prove(self, request: ProofRequest) -> ProofReceipt:
        created_at = _now_ms()
        unsigned = ProofReceipt(
            provider=self.name,
            proof=None,
            proof_ref=None,
            public_inputs=request.public_inputs,
            witness_commitment=request.witness_commitment,
            model_version=request.model_version,
            circuit_version=request.circuit_version,
            task_id=request.task_id,
            order_id=request.order_id,
            nonce=request.nonce,
            created_at=created_at,
            expires_at=request.expires_at,
            proof_digest="",
            metadata={
                "fixture_version": "1.0.0",
                "security": "test-only",
            },
        )
        proof = self._fixture_proof(unsigned.proof_payload())
        return ProofReceipt(
            **{
                **unsigned.to_dict(),
                "public_inputs": unsigned.public_inputs,
                "proof": proof,
                "proof_digest": _proof_digest(proof),
            }
        )

    def verify(
        self,
        receipt: ProofReceipt,
        expected: VerificationContext,
    ) -> VerificationResult:
        invalid = self._check_binding(receipt, expected)
        if invalid is not None:
            return invalid
        now = expected.now_ms if expected.now_ms is not None else _now_ms()
        expected_proof = self._fixture_proof(receipt.proof_payload())
        if receipt.proof != expected_proof:
            return _invalid_result(
                self.name,
                "FIXTURE_PROOF_INVALID",
                "fixture proof does not authenticate the receipt fields",
                verified_at=now,
            )
        self._mark_verified(receipt)
        return VerificationResult(
            valid=True,
            provider=self.name,
            error_code=None,
            error_message=None,
            verified_at=now,
            metadata={
                "fixture_version": "1.0.0",
                "security": "test-only",
            },
        )

    def health_check(self) -> ProviderHealth:
        required = ("valid_v1.json", "invalid_v1.json")
        present = {
            name: (self.fixture_dir / name).is_file()
            for name in required
        }
        healthy = all(present.values())
        return ProviderHealth(
            provider=self.name,
            healthy=healthy,
            status="ready" if healthy else "fixture_files_missing",
            checked_at=_now_ms(),
            metadata={
                "fixture_version": "1.0.0",
                "files": present,
                "security": "test-only",
            },
        )


class MockProofProvider(_BoundProvider):
    name = "mock"

    def prove(self, request: ProofRequest) -> ProofReceipt:
        created_at = _now_ms()
        proof = _MOCK_PREFIX + _sha256_text(
            f"{request.task_id}|{request.order_id}|{request.nonce}"
        )
        return ProofReceipt(
            provider=self.name,
            proof=proof,
            proof_ref=None,
            public_inputs=request.public_inputs,
            witness_commitment=request.witness_commitment,
            model_version=request.model_version,
            circuit_version=request.circuit_version,
            task_id=request.task_id,
            order_id=request.order_id,
            nonce=request.nonce,
            created_at=created_at,
            expires_at=request.expires_at,
            proof_digest=_proof_digest(proof),
            metadata={"mock": True, "security": "none"},
        )

    def verify(
        self,
        receipt: ProofReceipt,
        expected: VerificationContext,
    ) -> VerificationResult:
        invalid = self._check_binding(receipt, expected)
        if invalid is not None:
            return invalid
        now = expected.now_ms if expected.now_ms is not None else _now_ms()
        if not receipt.proof or not receipt.proof.startswith(_MOCK_PREFIX):
            return _invalid_result(
                self.name, "MOCK_PROOF_INVALID", "mock marker missing",
                verified_at=now,
            )
        self._mark_verified(receipt)
        return VerificationResult(
            valid=True,
            provider=self.name,
            error_code=None,
            error_message=None,
            verified_at=now,
            metadata={"mock": True, "security": "none"},
        )

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            healthy=True,
            status="development_only",
            checked_at=_now_ms(),
            metadata={"mock": True, "security": "none"},
        )


class EZKLProofProvider(_BoundProvider):
    name = "ezkl"

    def __init__(
        self,
        manager: Any | None = None,
        work_dir: str | Path | None = None,
        *,
        client: Any | None = None,
        manifest_path: str | Path | None = None,
        worker_python: str | Path | None = None,
        timeout_seconds: float | None = None,
    ):
        super().__init__()
        from .ezkl_worker_client import EzklWorkerClient

        artifact_root = Path(
            work_dir or getattr(manager, "work_dir", None) or "zk_artifacts"
        ).resolve()
        self.client = client or EzklWorkerClient(
            artifact_root=artifact_root,
            python_executable=worker_python,
            timeout_seconds=timeout_seconds or float(
                os.getenv("EZKL_WORKER_TIMEOUT_SECONDS", "120")
            ),
        )
        self.manifest_path = Path(
            manifest_path
            or os.getenv("EZKL_ARTIFACT_MANIFEST", "")
            or artifact_root / CIRCUIT_VERSION / MODEL_VERSION / "manifest.json"
        ).resolve()

    def prove(self, request: ProofRequest) -> ProofReceipt:
        prices = request.prover_inputs.get("prices")
        if not isinstance(prices, (list, tuple)):
            raise ProofProviderError(
                provider=self.name,
                error_code="PROVER_INPUTS_MISSING",
                error_message="EZKL prover requires a prices sequence",
            )
        from .ezkl_worker_client import EzklWorkerError

        try:
            worker_result = self.client.prove(
                prices=list(prices),
                manifest_path=self.manifest_path,
                model_version=request.model_version,
                circuit_version=request.circuit_version,
            )
        except EzklWorkerError as exc:
            raise ProofProviderError(
                provider=self.name, error_code=exc.code,
                error_message=exc.summary, metadata=exc.metadata,
            ) from exc
        proof = worker_result.proof_hex
        if not proof:
            raise ProofProviderError(
                provider=self.name, error_code="EZKL_OUTPUT_MISSING",
                error_message="worker returned no proof",
            )
        created_at = _now_ms()
        response = worker_result.response
        return ProofReceipt(
            provider=self.name,
            proof=proof,
            proof_ref=None,
            public_inputs=request.public_inputs,
            witness_commitment=request.witness_commitment,
            model_version=request.model_version,
            circuit_version=request.circuit_version,
            task_id=request.task_id,
            order_id=request.order_id,
            nonce=request.nonce,
            created_at=created_at,
            expires_at=request.expires_at,
            proof_digest=_proof_digest(proof),
            metadata={
                "backend": "ezkl-worker",
                "worker_environment_digest": response.worker_environment_digest,
                "artifact_manifest_digest": self._manifest_digest(),
                "proof_digest": response.proof_digest,
                "public_input_digest": _sha256_text(
                    _canonical_json(list(request.public_inputs))
                ),
                "verification_status": "not_yet_verified",
            },
        )

    def verify(
        self,
        receipt: ProofReceipt,
        expected: VerificationContext,
    ) -> VerificationResult:
        invalid = self._check_binding(receipt, expected)
        if invalid is not None:
            return invalid
        now = expected.now_ms if expected.now_ms is not None else _now_ms()
        try:
            proof_bytes = bytes.fromhex(receipt.proof or "")
        except ValueError:
            return _invalid_result(
                self.name, "PROOF_ENCODING_INVALID", "EZKL proof must be hex",
                verified_at=now,
            )

        from .ezkl_worker_client import EzklWorkerError

        try:
            worker_result = self.client.verify(
                proof=proof_bytes,
                manifest_path=self.manifest_path,
                model_version=receipt.model_version,
                circuit_version=receipt.circuit_version,
            )
            valid = bool(worker_result.response.verification_result)
        except EzklWorkerError as exc:
            return _invalid_result(
                self.name,
                exc.code,
                exc.summary,
                verified_at=now,
                metadata=exc.metadata,
            )

        if not valid:
            return _invalid_result(
                self.name, "EZKL_PROOF_INVALID", "EZKL rejected the proof",
                verified_at=now,
            )
        self._mark_verified(receipt)
        return VerificationResult(
            valid=True,
            provider=self.name,
            error_code=None,
            error_message=None,
            verified_at=now,
            metadata={
                "backend": "ezkl-worker",
                "worker_environment_digest": (
                    worker_result.response.worker_environment_digest
                ),
                "artifact_manifest_digest": self._manifest_digest(),
            },
        )

    def _manifest_digest(self) -> str:
        from .ezkl_artifacts import load_and_validate_manifest

        return load_and_validate_manifest(
            self.manifest_path,
            expected_circuit=CIRCUIT_VERSION,
            expected_model=MODEL_VERSION,
        ).manifest_digest

    def health_check(self) -> ProviderHealth:
        from .ezkl_artifacts import load_and_validate_manifest

        try:
            manifest = load_and_validate_manifest(
                self.manifest_path,
                expected_circuit=CIRCUIT_VERSION,
                expected_model=MODEL_VERSION,
            )
            healthy = True
            metadata = {"artifact_manifest_digest": manifest.manifest_digest}
        except Exception as exc:
            healthy = False
            metadata = {"manifest": "invalid", "cause_type": type(exc).__name__}
        return ProviderHealth(
            provider=self.name,
            healthy=healthy,
            status="ready" if healthy else "artifacts_missing",
            checked_at=_now_ms(),
            metadata=metadata,
        )


_ALLOWED_PROVIDERS = {
    "development": {"ezkl", "fixture", "mock"},
    "test": {"ezkl", "fixture"},
    "production": {"ezkl"},
}


def build_proof_provider(
    *,
    app_env: str | None = None,
    provider_name: str | None = None,
    work_dir: str | Path | None = None,
    fixture_dir: str | Path | None = None,
) -> ProofProvider:
    environment = (app_env or os.getenv("APP_ENV", "development")).lower()
    if environment not in _ALLOWED_PROVIDERS:
        raise ProviderConfigurationError(
            provider="configuration",
            error_code="APP_ENV_INVALID",
            error_message=f"unsupported APP_ENV: {environment}",
        )

    default_provider = "ezkl" if environment == "production" else "fixture"
    selected = (provider_name or os.getenv("PROOF_PROVIDER", default_provider)).lower()
    if selected not in _ALLOWED_PROVIDERS[environment]:
        raise ProviderConfigurationError(
            provider=selected,
            error_code="PROVIDER_FORBIDDEN",
            error_message=(
                f"PROOF_PROVIDER={selected} is forbidden in APP_ENV={environment}"
            ),
            metadata={"app_env": environment},
        )

    if selected == "ezkl":
        configured_work_dir = work_dir or os.getenv("ZK_WORK_DIR")
        worker_python = os.getenv("EZKL_WORKER_PYTHON")
        manifest_path = os.getenv("EZKL_ARTIFACT_MANIFEST")
        if environment == "production" and (
            configured_work_dir is None
            or worker_python is None
            or manifest_path is None
        ):
            raise ProviderConfigurationError(
                provider="ezkl",
                error_code="EZKL_CONFIG_MISSING",
                error_message=(
                    "production requires ZK_WORK_DIR, EZKL_WORKER_PYTHON, "
                    "and EZKL_ARTIFACT_MANIFEST"
                ),
            )
        provider: ProofProvider = EZKLProofProvider(
            work_dir=configured_work_dir or "zk_artifacts",
            worker_python=worker_python,
            manifest_path=manifest_path,
        )
    elif selected == "fixture":
        provider = FixtureProofProvider(
            fixture_dir=fixture_dir or os.getenv("PROOF_FIXTURE_DIR")
        )
    else:
        provider = MockProofProvider()

    health = provider.health_check()
    if environment == "production" and not health.healthy:
        raise ProviderConfigurationError(
            provider=provider.name,
            error_code="PROVIDER_UNHEALTHY",
            error_message=f"production proof provider is not ready: {health.status}",
            metadata=health.metadata,
        )

    if environment == "development" and selected in {"fixture", "mock"}:
        logger.warning(
            "proof_provider_development_downgrade",
            extra={
                "event": "proof_provider_development_downgrade",
                "app_env": environment,
                "provider": selected,
                "security": health.metadata.get("security", "non-production"),
            },
        )
    return provider


@lru_cache(maxsize=8)
def _cached_provider(
    app_env: str,
    provider_name: str,
    work_dir: str | None,
    fixture_dir: str | None,
) -> ProofProvider:
    return build_proof_provider(
        app_env=app_env,
        provider_name=provider_name,
        work_dir=work_dir,
        fixture_dir=fixture_dir,
    )


def get_proof_provider() -> ProofProvider:
    app_env = os.getenv("APP_ENV", "development").lower()
    default_provider = "ezkl" if app_env == "production" else "fixture"
    provider_name = os.getenv("PROOF_PROVIDER", default_provider).lower()
    return _cached_provider(
        app_env,
        provider_name,
        os.getenv("ZK_WORK_DIR"),
        os.getenv("PROOF_FIXTURE_DIR"),
    )


def reset_proof_provider_cache() -> None:
    _cached_provider.cache_clear()
