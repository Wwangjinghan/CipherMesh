"""Validated application configuration for CipherMesh.

Secrets are represented with ``SecretStr`` and are never included in public
configuration summaries.  Existing environment variable names remain
supported, but startup code consumes this single boundary.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Mapping

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator


PROFILE_DEFAULTS: dict[str, dict[str, object]] = {
    "demo-offline": {
        "app_env": "development",
        "database_url": "sqlite+aiosqlite:///.runtime/ciphermesh-demo.db",
        "research_mode": "offline",
        "proof_provider": "fixture",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "demo",
        "approval_signature_mode": "DISABLED",
    },
    "demo-recording": {
        "app_env": "development",
        "database_url": "sqlite+aiosqlite:///data/ciphermesh-recording.sqlite",
        "research_mode": "offline",
        "proof_provider": "fixture",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "demo",
        "approval_signature_mode": "DISABLED",
    },
    "demo-signed": {
        "app_env": "development",
        "database_url": "sqlite+aiosqlite:///.runtime/ciphermesh-signed-demo.db",
        "research_mode": "offline",
        "proof_provider": "fixture",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "demo",
        "approval_signature_mode": "EIP712_V1",
        "signature_environment": "demo-signed",
    },
    "demo-real-zk": {
        "app_env": "development",
        "database_url": "sqlite+aiosqlite:///.runtime/ciphermesh-real-zk-demo.db",
        "research_mode": "offline",
        "proof_provider": "ezkl",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "demo",
        "approval_signature_mode": "DISABLED",
        "zk_work_dir": ".runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1",
        "ezkl_repo_path": ".runtime/ezkl-repo",
        "ezkl_artifact_root": ".runtime/zk-artifacts",
        "ezkl_artifact_manifest": ".runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json",
    },
    "demo-testnet": {
        "app_env": "development",
        "database_url": "sqlite+aiosqlite:///.runtime/ciphermesh-testnet-demo.db",
        "research_mode": "offline",
        "proof_provider": "fixture",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "demo",
        "approval_signature_mode": "DISABLED",
        "testnet_settlement_enabled": True,
        "testnet_network": "ethereum-sepolia",
        "testnet_chain_id": 11155111,
    },
    "test": {
        "app_env": "test",
        "database_url": "sqlite+aiosqlite:///:memory:",
        "research_mode": "offline",
        "proof_provider": "fixture",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "demo",
        "approval_signature_mode": "DISABLED",
    },
    "production-guarded": {
        "app_env": "production",
        "research_mode": "offline",
        "proof_provider": "ezkl",
        "execution_router": "mock",
        "simulated_funds_only": True,
        "enable_noise_orders": False,
        "operator_auth_mode": "token",
        "approval_signature_mode": "DISABLED",
    },
}


ENV_FIELDS = {
    "APP_ENV": "app_env",
    "LOG_LEVEL": "log_level",
    "DATABASE_URL": "database_url",
    "LEDGER_DB_URL": "database_url",
    "API_HOST": "api_host",
    "API_PORT": "api_port",
    "CORS_ALLOWED_ORIGINS": "cors_allowed_origins",
    "RESEARCH_MODE": "research_mode",
    "LLM_BASE_URL": "llm_base_url",
    "LLM_API_KEY": "llm_api_key",
    "LLM_MODEL": "llm_model",
    "RAG_CORPUS_PATH": "rag_corpus_path",
    "RAG_TOP_K": "rag_top_k",
    "PROOF_PROVIDER": "proof_provider",
    "ZK_WORK_DIR": "zk_work_dir",
    "EZKL_WORKER_PYTHON": "ezkl_worker_python",
    "EZKL_REPO_PATH": "ezkl_repo_path",
    "EZKL_ARTIFACT_ROOT": "ezkl_artifact_root",
    "EZKL_ARTIFACT_MANIFEST": "ezkl_artifact_manifest",
    "EZKL_WORKER_TIMEOUT_SECONDS": "ezkl_worker_timeout_seconds",
    "EZKL_CIRCUIT_VERSION": "ezkl_circuit_version",
    "CIRCUIT_VERSION": "ezkl_circuit_version",
    "EZKL_MODEL_VERSION": "ezkl_model_version",
    "MODEL_VERSION": "ezkl_model_version",
    "EXECUTION_ROUTER": "execution_router",
    "SIMULATED_FUNDS_ONLY": "simulated_funds_only",
    "ENABLE_NOISE_ORDERS": "enable_noise_orders",
    "OPERATOR_AUTH_MODE": "operator_auth_mode",
    "OPERATOR_TOKEN": "operator_token",
    "APPROVAL_TTL_SECONDS": "approval_ttl_seconds",
    "APPROVAL_TEST_OPERATORS": "approval_test_operators",
    "APPROVAL_OPERATOR_IDS": "approval_operator_ids",
    "APPROVAL_SIGNATURE_MODE": "approval_signature_mode",
    "SIGNATURE_PROJECT_ID": "signature_project_id",
    "SIGNATURE_DEPLOYMENT_ID": "signature_deployment_id",
    "SIGNATURE_ENVIRONMENT": "signature_environment",
    "EIP712_CHAIN_ID": "eip712_chain_id",
    "TESTNET_SETTLEMENT_ENABLED": "testnet_settlement_enabled",
    "TESTNET_NETWORK": "testnet_network",
    "TESTNET_CHAIN_ID": "testnet_chain_id",
    "TESTNET_RPC_URL": "testnet_rpc_url",
    "TESTNET_SETTLEMENT_CONTRACT": "testnet_settlement_contract",
    "TESTNET_BASE_TOKEN_ADDRESS": "testnet_base_token_address",
    "TESTNET_QUOTE_TOKEN_ADDRESS": "testnet_quote_token_address",
    "TESTNET_BUYER_ADDRESS": "testnet_buyer_address",
    "TESTNET_SELLER_ADDRESS": "testnet_seller_address",
    "TESTNET_SUBMITTER_ADDRESS": "testnet_submitter_address",
    "TESTNET_CONFIRMATIONS": "testnet_confirmations",
    "TESTNET_CONTRACT_ABI_PATH": "testnet_contract_abi_path",
}


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


class Settings(BaseModel):
    profile: str = "demo-offline"

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "sqlite+aiosqlite:///ledger.db"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    cors_allow_credentials: bool = True

    research_mode: str = "offline"
    llm_base_url: str = ""
    llm_api_key: SecretStr | None = None
    llm_model: str = ""
    rag_corpus_path: str = "src/agent_protocol/research_corpus"
    rag_top_k: int = Field(default=3, ge=1, le=20)

    proof_provider: str = "fixture"
    zk_work_dir: str = ""
    ezkl_worker_python: str = ""
    ezkl_repo_path: str = ""
    ezkl_artifact_root: str = ""
    ezkl_artifact_manifest: str = ""
    ezkl_worker_timeout_seconds: float = Field(default=120, gt=0, le=3600)
    ezkl_circuit_version: str = "ezkl-bb-v1"
    ezkl_model_version: str = "bollinger-band-v1"

    execution_router: str = "mock"
    simulated_funds_only: bool = True
    enable_noise_orders: bool = False

    operator_auth_mode: str = "demo"
    operator_token: SecretStr | None = None
    approval_ttl_seconds: int = Field(default=300, ge=30, le=86_400)
    approval_test_operators: list[str] = Field(
        default_factory=lambda: [
            "test-operator", "agent-a-approver", "agent-b-approver"
        ]
    )
    approval_operator_ids: list[str] = Field(default_factory=list)
    approval_signature_mode: str = "DISABLED"
    signature_project_id: str = "ciphermesh"
    signature_deployment_id: str = "local-demo"
    signature_environment: str = "development"
    eip712_chain_id: int = Field(default=31337, ge=0)

    testnet_settlement_enabled: bool = False
    testnet_network: str = "disabled"
    testnet_chain_id: int = Field(default=11155111, ge=1)
    testnet_rpc_url: SecretStr | None = None
    testnet_settlement_contract: str = ""
    testnet_base_token_address: str = ""
    testnet_quote_token_address: str = ""
    testnet_buyer_address: str = ""
    testnet_seller_address: str = ""
    testnet_submitter_address: str = ""
    testnet_confirmations: int = Field(default=2, ge=1, le=128)
    testnet_contract_abi_path: str = (
        "contracts/artifacts/CipherMeshTestnetSettlementV1.json"
    )

    @field_validator(
        "app_env", "log_level", "research_mode", "proof_provider",
        "execution_router", "operator_auth_mode", "testnet_network",
    )
    @classmethod
    def normalize_enum_like(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("approval_signature_mode")
    @classmethod
    def normalize_signature_mode(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator(
        "cors_allowed_origins", "approval_test_operators",
        "approval_operator_ids", mode="before",
    )
    @classmethod
    def parse_csv(cls, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def validate_security_boundary(self) -> "Settings":
        if self.profile not in PROFILE_DEFAULTS:
            raise ValueError(f"unknown configuration profile: {self.profile}")
        if self.app_env not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        if self.research_mode not in {"offline", "llm"}:
            raise ValueError("RESEARCH_MODE must be offline or llm")
        if self.proof_provider not in {"fixture", "ezkl"}:
            raise ValueError("PROOF_PROVIDER must be fixture or ezkl")
        if self.execution_router != "mock":
            raise ValueError("the current MVP forbids real execution routers")
        if not self.simulated_funds_only:
            raise ValueError("the current MVP requires SIMULATED_FUNDS_ONLY=true")
        if self.approval_signature_mode not in {"DISABLED", "EIP712_V1"}:
            raise ValueError("APPROVAL_SIGNATURE_MODE must be DISABLED or EIP712_V1")
        if self.profile == "demo-signed" and self.approval_signature_mode != "EIP712_V1":
            raise ValueError("demo-signed requires EIP712_V1 approvals")
        if self.profile != "demo-signed" and self.approval_signature_mode != "DISABLED":
            raise ValueError("signed approval is opt-in through demo-signed only")
        if self.profile != "demo-testnet" and self.testnet_settlement_enabled:
            raise ValueError("testnet settlement is opt-in through demo-testnet only")
        if self.profile == "demo-testnet":
            if not self.testnet_settlement_enabled:
                raise ValueError("demo-testnet requires testnet settlement")
            if self.testnet_network != "ethereum-sepolia" or self.testnet_chain_id != 11155111:
                raise ValueError("demo-testnet is fixed to Ethereum Sepolia chain 11155111")
            required = {
                "TESTNET_RPC_URL": self.testnet_rpc_url,
                "TESTNET_SETTLEMENT_CONTRACT": self.testnet_settlement_contract,
                "TESTNET_BASE_TOKEN_ADDRESS": self.testnet_base_token_address,
                "TESTNET_QUOTE_TOKEN_ADDRESS": self.testnet_quote_token_address,
                "TESTNET_BUYER_ADDRESS": self.testnet_buyer_address,
                "TESTNET_SELLER_ADDRESS": self.testnet_seller_address,
                "TESTNET_SUBMITTER_ADDRESS": self.testnet_submitter_address,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    "demo-testnet configuration is incomplete: " + ", ".join(missing)
                )
            for name, value in required.items():
                if name == "TESTNET_RPC_URL":
                    continue
                if not isinstance(value, str) or not (
                    value.startswith("0x") and len(value) == 42
                ):
                    raise ValueError(f"{name} must be a 20-byte EVM address")
                try:
                    bytes.fromhex(value[2:])
                except ValueError as exc:
                    raise ValueError(f"{name} must be a hexadecimal EVM address") from exc
        if self.app_env == "production" and self.enable_noise_orders:
            raise ValueError("production-guarded forbids noise orders")
        if "*" in self.cors_allowed_origins and self.cors_allow_credentials:
            raise ValueError("credentialed CORS cannot use wildcard origins")
        if self.research_mode == "llm" and (
            not self.llm_base_url or not self.llm_model or self.llm_api_key is None
        ):
            raise ValueError("online LLM mode requires base URL, model, and API key")
        if self.proof_provider == "ezkl":
            required = {
                "ZK_WORK_DIR": self.zk_work_dir,
                "EZKL_REPO_PATH": self.ezkl_repo_path,
                "EZKL_ARTIFACT_ROOT": self.ezkl_artifact_root,
                "EZKL_ARTIFACT_MANIFEST": self.ezkl_artifact_manifest,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    "real EZKL configuration is incomplete: " + ", ".join(missing)
                )
        if self.app_env == "production":
            if self.proof_provider != "ezkl":
                raise ValueError("production-guarded requires real EZKL")
            if not self.ezkl_worker_python:
                raise ValueError(
                    "production-guarded requires EZKL_WORKER_PYTHON"
                )
            if self.operator_auth_mode != "token" or self.operator_token is None:
                raise ValueError(
                    "production-guarded requires configured operator token auth"
                )
        return self

    def public_summary(self) -> dict[str, object]:
        """Return a deliberately non-secret, path-minimised status summary."""
        return {
            "profile": self.profile,
            "app_env": self.app_env,
            "research_mode": self.research_mode,
            "proof_provider": self.proof_provider,
            "execution_router": self.execution_router,
            "simulated_funds_only": self.simulated_funds_only,
            "noise_orders": self.enable_noise_orders,
            "operator_auth_mode": self.operator_auth_mode,
            "approval_signature_mode": self.approval_signature_mode,
            "signature_environment": self.signature_environment,
            "testnet": {
                "enabled": self.testnet_settlement_enabled,
                "network": self.testnet_network,
                "chain_id": self.testnet_chain_id,
                "rpc_configured": self.testnet_rpc_url is not None,
                "contract_configured": bool(self.testnet_settlement_contract),
                "assets": "test-only tBTC / tUSDC" if self.testnet_settlement_enabled else "none",
                "residual_router": "mock",
            },
            "api": {"host": self.api_host, "port": self.api_port},
        }

    def apply_compatibility_environment(self) -> None:
        """Populate legacy names without replacing values already supplied."""
        values = {
            "CIPHERMESH_PROFILE": self.profile,
            "APP_ENV": self.app_env,
            "LOG_LEVEL": self.log_level.upper(),
            "DATABASE_URL": self.database_url,
            "LEDGER_DB_URL": self.database_url,
            "RESEARCH_MODE": self.research_mode,
            "RAG_CORPUS_PATH": self.rag_corpus_path,
            "RAG_TOP_K": str(self.rag_top_k),
            "PROOF_PROVIDER": self.proof_provider,
            "ZK_WORK_DIR": self.zk_work_dir,
            "EZKL_WORKER_PYTHON": self.ezkl_worker_python,
            "EZKL_REPO_PATH": self.ezkl_repo_path,
            "EZKL_ARTIFACT_ROOT": self.ezkl_artifact_root,
            "EZKL_ARTIFACT_MANIFEST": self.ezkl_artifact_manifest,
            "EZKL_WORKER_TIMEOUT_SECONDS": str(
                self.ezkl_worker_timeout_seconds
            ),
            "EZKL_CIRCUIT_VERSION": self.ezkl_circuit_version,
            "EZKL_MODEL_VERSION": self.ezkl_model_version,
            "CIRCUIT_VERSION": self.ezkl_circuit_version,
            "MODEL_VERSION": self.ezkl_model_version,
            "EXECUTION_ROUTER": self.execution_router,
            "SIMULATED_FUNDS_ONLY": str(self.simulated_funds_only).lower(),
            "ENABLE_NOISE_ORDERS": str(self.enable_noise_orders).lower(),
            "OPERATOR_AUTH_MODE": self.operator_auth_mode,
            "APPROVAL_TTL_SECONDS": str(self.approval_ttl_seconds),
            "APPROVAL_TEST_OPERATORS": ",".join(self.approval_test_operators),
            "APPROVAL_OPERATOR_IDS": ",".join(self.approval_operator_ids),
            "APPROVAL_SIGNATURE_MODE": self.approval_signature_mode,
            "SIGNATURE_PROJECT_ID": self.signature_project_id,
            "SIGNATURE_DEPLOYMENT_ID": self.signature_deployment_id,
            "SIGNATURE_ENVIRONMENT": self.signature_environment,
            "EIP712_CHAIN_ID": str(self.eip712_chain_id),
            "TESTNET_SETTLEMENT_ENABLED": str(self.testnet_settlement_enabled).lower(),
            "TESTNET_NETWORK": self.testnet_network,
            "TESTNET_CHAIN_ID": str(self.testnet_chain_id),
            "TESTNET_SETTLEMENT_CONTRACT": self.testnet_settlement_contract,
            "TESTNET_BASE_TOKEN_ADDRESS": self.testnet_base_token_address,
            "TESTNET_QUOTE_TOKEN_ADDRESS": self.testnet_quote_token_address,
            "TESTNET_BUYER_ADDRESS": self.testnet_buyer_address,
            "TESTNET_SELLER_ADDRESS": self.testnet_seller_address,
            "TESTNET_SUBMITTER_ADDRESS": self.testnet_submitter_address,
            "TESTNET_CONFIRMATIONS": str(self.testnet_confirmations),
            "TESTNET_CONTRACT_ABI_PATH": self.testnet_contract_abi_path,
        }
        if self.testnet_rpc_url is not None:
            values["TESTNET_RPC_URL"] = self.testnet_rpc_url.get_secret_value()
        if self.llm_base_url:
            values["LLM_BASE_URL"] = self.llm_base_url
        if self.llm_model:
            values["LLM_MODEL"] = self.llm_model
        if self.llm_api_key is not None:
            values["LLM_API_KEY"] = self.llm_api_key.get_secret_value()
        if self.operator_token is not None:
            values["OPERATOR_TOKEN"] = self.operator_token.get_secret_value()
        for key, value in values.items():
            if value != "":
                os.environ.setdefault(key, value)


def load_settings(
    profile: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    profile_dir: Path | None = None,
) -> Settings:
    source = dict(os.environ if environ is None else environ)
    selected = profile or source.get("CIPHERMESH_PROFILE", "demo-offline")
    if selected not in PROFILE_DEFAULTS:
        raise ValueError(f"unknown configuration profile: {selected}")
    values: dict[str, object] = {
        "profile": selected,
        **PROFILE_DEFAULTS[selected],
    }
    root = profile_dir or Path(__file__).resolve().parents[1] / "config" / "profiles"
    profile_values = _parse_env_file(root / f"{selected}.env")
    for key, value in {**profile_values, **source}.items():
        field = ENV_FIELDS.get(key)
        if field is not None and value != "":
            values[field] = value
    return Settings.model_validate(values)


@lru_cache(maxsize=8)
def get_settings(profile: str | None = None) -> Settings:
    return load_settings(profile)


def clear_settings_cache() -> None:
    get_settings.cache_clear()
