from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from web3 import Web3


@dataclass(frozen=True)
class SC6113Config:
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
    batch_ttl_seconds: int = 600
    permit_grace_seconds: int = 300
    max_proof_bytes: int = 2_000_000

    def __post_init__(self) -> None:
        if self.chain_id <= 0:
            raise ValueError("SC6113_CHAIN_ID_INVALID")
        for field in ("settlement_contract", "base_token", "quote_token"):
            value = getattr(self, field)
            if not Web3.is_address(value) or int(value, 16) == 0:
                raise ValueError(f"{field.upper()}_INVALID")
        if self.base_token.lower() == self.quote_token.lower():
            raise ValueError("SC6113_TOKEN_PAIR_INVALID")
        for field in ("policy_hash", "intent_policy_hash", "policy_version_hash"):
            value = getattr(self, field)
            if len(value.removeprefix("0x")) != 64:
                raise ValueError(f"{field.upper()}_INVALID")
            decoded = bytes.fromhex(value.removeprefix("0x"))
            if decoded == bytes(32):
                raise ValueError(f"{field.upper()}_INVALID")
        if not self.rpc_url or not self.service_private_key:
            raise ValueError("SC6113_SIGNER_OR_RPC_MISSING")
        if not 1 <= self.batch_ttl_seconds <= 3600:
            raise ValueError("SC6113_BATCH_TTL_INVALID")
        if not 0 <= self.permit_grace_seconds <= 900:
            raise ValueError("SC6113_PERMIT_GRACE_INVALID")

    @classmethod
    def from_env(cls) -> "SC6113Config":
        root = Path(os.getenv("EZKL_ARTIFACT_ROOT", ".runtime/zk-artifacts")).resolve()
        manifest = Path(os.getenv(
            "EZKL_ARTIFACT_MANIFEST",
            str(root / "ezkl-bb-v1" / "bollinger-band-v1" / "manifest.json"),
        )).resolve()
        return cls(
            rpc_url=os.getenv("SC6113_RPC_URL", ""),
            chain_id=int(os.getenv("SC6113_CHAIN_ID", "0")),
            settlement_contract=os.getenv("SC6113_V2_CONTRACT", ""),
            base_token=os.getenv("SC6113_BASE_TOKEN", ""),
            quote_token=os.getenv("SC6113_QUOTE_TOKEN", ""),
            artifact_root=root,
            manifest_path=manifest,
            database_path=Path(os.getenv("SC6113_IDEMPOTENCY_DB", ".runtime/sc6113/idempotency.sqlite3")).resolve(),
            service_private_key=os.getenv("SC6113_PERMIT_PRIVATE_KEY", ""),
            policy_hash=os.getenv("SC6113_POLICY_HASH", ""),
            intent_policy_hash=os.getenv("SC6113_INTENT_POLICY_HASH", ""),
            policy_version_hash=os.getenv("SC6113_POLICY_VERSION_HASH", ""),
            allow_unsafe_ezkl=os.getenv("SC6113_ALLOW_UNSAFE_EZKL", "").strip() == "1",
            worker_python=os.getenv("EZKL_WORKER_PYTHON"),
            worker_timeout_seconds=float(os.getenv("EZKL_WORKER_TIMEOUT_SECONDS", "180")),
        )
