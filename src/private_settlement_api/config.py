from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from web3 import Web3


@dataclass(frozen=True)
class PrivateSettlementConfig:
    rpc_url: str
    chain_id: int
    settlement_contract: str
    base_token: str
    quote_token: str
    artifact_root: Path
    manifest_path: Path
    database_path: Path
    service_private_key: str
    policy_hash: str
    intent_policy_hash: str
    policy_version_hash: str
    allow_unsafe_ezkl: bool
    worker_python: str | None = None
    worker_timeout_seconds: float = 180.0
    intent_ttl_seconds: int = 1800
    batch_ttl_seconds: int = 600
    permit_grace_seconds: int = 300
    max_proof_bytes: int = 2_000_000
    operator_private_key: str | None = None
    operator_submission_enabled: bool = False
    operator_gas_limit: int = 8_000_000
    indexer_start_block: int = 0
    indexer_confirmations: int = 1
    indexer_chunk_size: int = 1000
    reorg_window: int = 12
    raw_retention_seconds: int = 604_800

    def __post_init__(self) -> None:
        if self.chain_id <= 0:
            raise ValueError("PRIVATE_SETTLEMENT_CHAIN_ID_INVALID")
        for field in ("settlement_contract", "base_token", "quote_token"):
            value = getattr(self, field)
            if not Web3.is_address(value) or int(value, 16) == 0:
                raise ValueError(f"{field.upper()}_INVALID")
        if self.base_token.lower() == self.quote_token.lower():
            raise ValueError("PRIVATE_SETTLEMENT_TOKEN_PAIR_INVALID")
        for field in ("policy_hash", "intent_policy_hash", "policy_version_hash"):
            value = getattr(self, field)
            if len(value.removeprefix("0x")) != 64:
                raise ValueError(f"{field.upper()}_INVALID")
            decoded = bytes.fromhex(value.removeprefix("0x"))
            if decoded == bytes(32):
                raise ValueError(f"{field.upper()}_INVALID")
        if not self.rpc_url or not self.service_private_key:
            raise ValueError("PRIVATE_SETTLEMENT_SIGNER_OR_RPC_MISSING")
        if not 1 <= self.intent_ttl_seconds <= 7200:
            raise ValueError("PRIVATE_SETTLEMENT_INTENT_TTL_INVALID")
        if not 1 <= self.batch_ttl_seconds <= 7200:
            raise ValueError("PRIVATE_SETTLEMENT_BATCH_TTL_INVALID")
        if not 0 <= self.permit_grace_seconds <= 900:
            raise ValueError("PRIVATE_SETTLEMENT_PERMIT_GRACE_INVALID")
        if self.operator_submission_enabled and not self.operator_private_key:
            raise ValueError("PRIVATE_SETTLEMENT_OPERATOR_KEY_MISSING")
        if self.operator_gas_limit < 500_000:
            raise ValueError("PRIVATE_SETTLEMENT_OPERATOR_GAS_LIMIT_INVALID")
        if self.indexer_start_block < 0 or self.indexer_confirmations < 1 or self.indexer_chunk_size < 1 or self.reorg_window < 1:
            raise ValueError("PRIVATE_SETTLEMENT_INDEXER_CONFIG_INVALID")
        if self.raw_retention_seconds < 60:
            raise ValueError("PRIVATE_SETTLEMENT_RAW_RETENTION_INVALID")

    @classmethod
    def from_env(cls) -> "PrivateSettlementConfig":
        root = Path(os.getenv("EZKL_ARTIFACT_ROOT", ".runtime/zk-artifacts")).resolve()
        manifest = Path(os.getenv(
            "EZKL_ARTIFACT_MANIFEST",
            str(root / "ezkl-bb-v1" / "bollinger-band-v1" / "manifest.json"),
        )).resolve()
        return cls(
            rpc_url=os.getenv("PRIVATE_SETTLEMENT_RPC_URL", ""),
            chain_id=int(os.getenv("PRIVATE_SETTLEMENT_CHAIN_ID", "0")),
            settlement_contract=os.getenv("PRIVATE_SETTLEMENT_V2_CONTRACT", ""),
            base_token=os.getenv("PRIVATE_SETTLEMENT_BASE_TOKEN", ""),
            quote_token=os.getenv("PRIVATE_SETTLEMENT_QUOTE_TOKEN", ""),
            artifact_root=root,
            manifest_path=manifest,
            database_path=Path(os.getenv("PRIVATE_SETTLEMENT_IDEMPOTENCY_DB", ".runtime/private-settlement/private-settlement.sqlite3")).resolve(),
            service_private_key=os.getenv("PRIVATE_SETTLEMENT_PERMIT_PRIVATE_KEY", ""),
            policy_hash=os.getenv("PRIVATE_SETTLEMENT_POLICY_HASH", ""),
            intent_policy_hash=os.getenv("PRIVATE_SETTLEMENT_INTENT_POLICY_HASH", ""),
            policy_version_hash=os.getenv("PRIVATE_SETTLEMENT_POLICY_VERSION_HASH", ""),
            allow_unsafe_ezkl=os.getenv("PRIVATE_SETTLEMENT_ALLOW_UNSAFE_EZKL", "").strip() == "1",
            worker_python=os.getenv("EZKL_WORKER_PYTHON"),
            worker_timeout_seconds=float(os.getenv("EZKL_WORKER_TIMEOUT_SECONDS", "180")),
            intent_ttl_seconds=int(os.getenv("PRIVATE_SETTLEMENT_INTENT_TTL_SECONDS", "1800")),
            batch_ttl_seconds=int(os.getenv("PRIVATE_SETTLEMENT_BATCH_TTL_SECONDS", "600")),
            permit_grace_seconds=int(os.getenv("PRIVATE_SETTLEMENT_PERMIT_GRACE_SECONDS", "300")),
            operator_private_key=os.getenv("PRIVATE_SETTLEMENT_OPERATOR_PRIVATE_KEY") or None,
            operator_submission_enabled=os.getenv("PRIVATE_SETTLEMENT_OPERATOR_SUBMISSION_ENABLED", "").strip() == "1",
            operator_gas_limit=int(os.getenv("PRIVATE_SETTLEMENT_OPERATOR_GAS_LIMIT", "8000000")),
            indexer_start_block=int(os.getenv("PRIVATE_SETTLEMENT_INDEXER_START_BLOCK", "0")),
            indexer_confirmations=int(os.getenv("PRIVATE_SETTLEMENT_INDEXER_CONFIRMATIONS", "1")),
            indexer_chunk_size=int(os.getenv("PRIVATE_SETTLEMENT_INDEXER_CHUNK_SIZE", "1000")),
            reorg_window=int(os.getenv("PRIVATE_SETTLEMENT_REORG_WINDOW", "12")),
            raw_retention_seconds=int(os.getenv("PRIVATE_SETTLEMENT_RAW_RETENTION_SECONDS", "604800")),
        )
