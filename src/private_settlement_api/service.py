from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak
from web3 import Web3

from ..privacy.ezkl_artifacts import load_and_validate_manifest, resolve_within
from ..privacy.proof_provider import (
    CIRCUIT_VERSION,
    MODEL_VERSION,
    EZKLProofProvider,
    ProofReceipt,
    VerificationContext,
    _proof_digest,
)
from ..privacy.ezkl_worker_client import EzklWorkerClient, EzklWorkerError
from ..private_settlement.commitments import (
    fill_leaf,
    fills_root,
    intent_check_leaf,
    intent_root,
    ordered_record_root,
    proof_evidence_leaf,
)
from ..private_settlement.eip712 import DOMAIN_NAME, DOMAIN_VERSION, TYPES, digest
from ..private_settlement.matcher import BatchInput, Intent as MatchIntent, match_batch
from .config import PrivateSettlementConfig

logger = logging.getLogger("ciphermesh.private_settlement")
UINT256_MAX = 2**256 - 1
UINT64_MAX = 2**64 - 1
PAIR_TYPEHASH = keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_PAIR_V2")
INTENT_ID_TYPEHASH = keccak(text="IntentIdV2(address owner,bytes32 pairId,uint256 nonce)")
MATCHER_VERSION = "CIPHERMESH_PRIVATE_SETTLEMENT_INTEGER_UNIFORM_V1"
V2_MIN_ABI = [
    {"inputs": [], "name": "pairId", "outputs": [{"type": "bytes32", "name": ""}], "stateMutability": "view", "type": "function"},
    {"inputs": [], "name": "verifierEpoch", "outputs": [{"type": "uint256", "name": ""}], "stateMutability": "view", "type": "function"},
    {"inputs": [], "name": "verifierSigner", "outputs": [{"type": "address", "name": ""}], "stateMutability": "view", "type": "function"},
    {"inputs": [{"type": "address", "name": ""}, {"type": "uint256", "name": ""}], "name": "usedIntentNonce", "outputs": [{"type": "bool", "name": ""}], "stateMutability": "view", "type": "function"},
    {"inputs": [{"type": "address", "name": ""}, {"type": "uint256", "name": ""}], "name": "usedAllocationNonce", "outputs": [{"type": "bool", "name": ""}], "stateMutability": "view", "type": "function"},
    {"inputs": [{"type": "address", "name": ""}, {"type": "uint256", "name": ""}], "name": "usedPermitNonce", "outputs": [{"type": "bool", "name": ""}], "stateMutability": "view", "type": "function"},
]
INTENT_FIELDS = (
    "intentId", "owner", "pairId", "baseToken", "quoteToken", "side",
    "quantityBaseAtoms", "limitPriceQuoteAtomsPerBaseAtom", "maxPayAtoms",
    "minReceiveAtoms", "nonce", "deadline", "policyHash",
)
REQUEST_KEYS = {"idempotencyKey", "intents"}
ITEM_KEYS = {"intent", "signature", "proofHex"}


class PrivateSettlementError(Exception):
    def __init__(self, code: str, stage: str, status: int = 422, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.stage = stage
        self.status = status
        self.retryable = retryable


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _hex32(value: bytes | str) -> str:
    raw = bytes.fromhex(value.removeprefix("0x")) if isinstance(value, str) else value
    if len(raw) != 32:
        raise ValueError("EXPECTED_BYTES32")
    return "0x" + raw.hex()


def _u256(value: Any, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > UINT256_MAX:
        raise PrivateSettlementError(code, "intent_check")
    return value


def _domain(chain_id: int, contract: str) -> dict[str, Any]:
    return {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": chain_id, "verifyingContract": contract}


def _typed_message(primary_type: str, message: dict, chain_id: int, contract: str):
    return encode_typed_data(full_message={
        "types": {"EIP712Domain": [
            {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
            {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"},
        ], primary_type: TYPES[primary_type]},
        "primaryType": primary_type, "domain": _domain(chain_id, contract), "message": message,
    })


class IdempotencyStore:
    """Persists exact successful responses, proof-to-intent associations and short nonce reservations."""

    LEASE_SECONDS = 600

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from .lifecycle import ensure_schema
        ensure_schema(self.path)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS private_settlement_requests (
                    idempotency_key TEXT PRIMARY KEY,
                    request_digest TEXT NOT NULL,
                    state TEXT NOT NULL,
                    started_at INTEGER NOT NULL,
                    response_json TEXT
                );
                CREATE TABLE IF NOT EXISTS private_settlement_proof_bindings (
                    proof_digest TEXT PRIMARY KEY,
                    intent_id TEXT NOT NULL,
                    intent_digest TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS private_settlement_intent_reservations (
                    owner TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    batch_id TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    PRIMARY KEY(owner, nonce)
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def claim(self, key: str, request_digest: str, now: int) -> tuple[str, dict | None]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM private_settlement_requests WHERE idempotency_key=?", (key,)).fetchone()
            if row is None:
                db.execute("INSERT INTO private_settlement_requests VALUES(?,?,?,?,NULL)", (key, request_digest, "PROCESSING", now))
                db.commit()
                return "OWNER", None
            if row["request_digest"] != request_digest:
                db.rollback()
                raise PrivateSettlementError("IDEMPOTENCY_KEY_REUSED", "idempotency", 409)
            if row["state"] == "SUCCEEDED":
                if row["response_json"] is None:
                    db.rollback()
                    raise PrivateSettlementError("IDEMPOTENCY_RESULT_EXPIRED", "idempotency", 410)
                db.commit()
                return "CACHED", json.loads(row["response_json"])
            if row["started_at"] + self.LEASE_SECONDS <= now:
                db.execute("UPDATE private_settlement_requests SET state='PROCESSING',started_at=? WHERE idempotency_key=?", (now, key))
                db.commit()
                return "OWNER", None
            db.commit()
            raise PrivateSettlementError("REQUEST_IN_PROGRESS", "idempotency", 409, True)

    def check_bindings(self, evidence: list[dict], intents: list[dict], now: int) -> None:
        with self._connect() as db:
            for record, intent in zip(evidence, intents, strict=True):
                old = db.execute("SELECT intent_id,intent_digest FROM private_settlement_proof_bindings WHERE proof_digest=?", (record["proofDigest"],)).fetchone()
                if old and (old["intent_id"].lower() != intent["intentId"].lower() or old["intent_digest"].lower() != intent["_digest"].lower()):
                    raise PrivateSettlementError("PROOF_INTENT_REBINDING", "intent_check", 409)
                reservation = db.execute("SELECT batch_id,expires_at FROM private_settlement_intent_reservations WHERE owner=? AND nonce=?", (intent["owner"].lower(), str(intent["nonce"]))).fetchone()
                if reservation and reservation["expires_at"] > now and reservation["batch_id"].lower() != intent["_batch_id"].lower():
                    raise PrivateSettlementError("INTENT_NONCE_PENDING", "intent_check", 409)

    def complete(self, key: str, request_digest: str, response: dict, evidence: list[dict], intents: list[dict], reservation_expiry: int, now: int, lifecycle_record: dict | None = None) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for record, intent in zip(evidence, intents, strict=True):
                old = db.execute("SELECT intent_id,intent_digest FROM private_settlement_proof_bindings WHERE proof_digest=?", (record["proofDigest"],)).fetchone()
                if old and (old["intent_id"].lower() != intent["intentId"].lower() or old["intent_digest"].lower() != intent["_digest"].lower()):
                    db.rollback()
                    raise PrivateSettlementError("PROOF_INTENT_REBINDING", "permit", 409)
                pending = db.execute("SELECT batch_id,expires_at FROM private_settlement_intent_reservations WHERE owner=? AND nonce=?", (intent["owner"].lower(), str(intent["nonce"]))).fetchone()
                if pending and pending["expires_at"] > now and pending["batch_id"].lower() != intent["_batch_id"].lower():
                    db.rollback()
                    raise PrivateSettlementError("INTENT_NONCE_PENDING", "permit", 409)
            for record, intent in zip(evidence, intents, strict=True):
                db.execute("INSERT OR IGNORE INTO private_settlement_proof_bindings VALUES(?,?,?)", (record["proofDigest"], intent["intentId"], intent["_digest"]))
                db.execute("INSERT INTO private_settlement_intent_reservations VALUES(?,?,?,?) ON CONFLICT(owner,nonce) DO UPDATE SET batch_id=excluded.batch_id,expires_at=excluded.expires_at", (intent["owner"].lower(), str(intent["nonce"]), intent["_batch_id"], reservation_expiry))
            cursor = db.execute("UPDATE private_settlement_requests SET state='SUCCEEDED',response_json=? WHERE idempotency_key=? AND request_digest=? AND state='PROCESSING'", (json.dumps(response, sort_keys=True, separators=(",", ":")), key, request_digest))
            if cursor.rowcount != 1:
                db.rollback()
                raise PrivateSettlementError("IDEMPOTENCY_LEASE_LOST", "permit", 409, True)
            if lifecycle_record is not None:
                from .lifecycle import BatchLifecycle
                BatchLifecycle.persist_prepared(
                    db, response["chainId"], response["settlementContract"], lifecycle_record, now,
                )
            db.execute("UPDATE private_settlement_attempts SET state='AWAITING_USER_SIGNATURES',error_code=NULL,updated_at=? WHERE idempotency_key=?",
                       (now, key))
            db.commit()

    def release(self, key: str, request_digest: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM private_settlement_requests WHERE idempotency_key=? AND request_digest=? AND state='PROCESSING'", (key, request_digest))


@dataclass(frozen=True)
class ChainSnapshot:
    chain_id: int
    block_timestamp: int
    pair_id: str
    verifier_epoch: int
    verifier_signer: str
    contract: Any


class V2ChainReader:
    def __init__(self, config: PrivateSettlementConfig):
        self.config = config

    def connect(self) -> ChainSnapshot:
        try:
            web3 = Web3(Web3.HTTPProvider(self.config.rpc_url, request_kwargs={"timeout": 10}))
            if not web3.is_connected():
                raise PrivateSettlementError("CHAIN_RPC_UNAVAILABLE", "chain_config", 503, True)
            chain_id = int(web3.eth.chain_id)
            if chain_id != self.config.chain_id:
                raise PrivateSettlementError("CHAIN_ID_NOT_ALLOWED", "chain_config", 409)
            contract = web3.eth.contract(address=Web3.to_checksum_address(self.config.settlement_contract), abi=V2_MIN_ABI)
            block = web3.eth.get_block("latest")
            return ChainSnapshot(
                chain_id, int(block["timestamp"]), Web3.to_hex(contract.functions.pairId().call()),
                int(contract.functions.verifierEpoch().call()), contract.functions.verifierSigner().call(), contract,
            )
        except PrivateSettlementError:
            raise
        except Exception:
            raise PrivateSettlementError("CHAIN_RPC_UNAVAILABLE", "chain_config", 503, True) from None


def compute_pair_id(chain_id: int, base_token: str, quote_token: str) -> str:
    return _hex32(keccak(encode(["bytes32", "uint256", "address", "address"], [PAIR_TYPEHASH, chain_id, Web3.to_checksum_address(base_token), Web3.to_checksum_address(quote_token)])))


def derive_intent_id(owner: str, pair_id: str, nonce: int) -> str:
    return _hex32(keccak(encode(["bytes32", "address", "bytes32", "uint256"], [INTENT_ID_TYPEHASH, Web3.to_checksum_address(owner), bytes.fromhex(pair_id.removeprefix("0x")), nonce])))


def decode_public_instances(proof_bytes: bytes, manifest_path: str | Path) -> tuple[list[int], int, list[int]]:
    try:
        proof_json = json.loads(proof_bytes)
        instances = proof_json["instances"][0]
        manifest = load_and_validate_manifest(manifest_path, expected_circuit=CIRCUIT_VERSION, expected_model=MODEL_VERSION)
        input_count = 1
        for dimension in manifest.input_shape:
            input_count *= dimension
        settings = json.loads((Path(manifest_path).resolve().parent / "settings.json").read_text(encoding="utf-8"))
        scales = settings.get("model_output_scales")
        if not isinstance(scales, list) or len(scales) != 5 or len(instances) != input_count + 5:
            raise ValueError("PUBLIC_INSTANCE_LAYOUT_MISMATCH")
        values = []
        for raw in instances:
            if not isinstance(raw, str):
                raise ValueError("PUBLIC_INSTANCE_ENCODING_INVALID")
            encoded = bytes.fromhex(raw.removeprefix("0x"))
            if not encoded or len(encoded) > 32:
                raise ValueError("PUBLIC_INSTANCE_ENCODING_INVALID")
            values.append(int.from_bytes(encoded, "little"))
        output_ints = values[input_count:]
        scale = scales[0]
        if isinstance(scale, bool) or not isinstance(scale, int) or scale < 0 or scale > 63 or any(value != scale for value in scales):
            raise ValueError("PUBLIC_OUTPUT_SCALE_INVALID")
        divisor = 1 << scale
        if output_ints[0] % divisor or output_ints[0] // divisor not in (0, 1, 2):
            raise ValueError("SIGNAL_ENCODING_INVALID")
        return values, output_ints[0] // divisor, output_ints
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        code = str(exc) if str(exc).isupper() else "PUBLIC_INSTANCE_DECODE_FAILED"
        raise PrivateSettlementError(code, "signal_decode", 422) from None


class PrivateSettlementService:
    def __init__(self, config: PrivateSettlementConfig, *, chain_reader=None, idempotency_store=None, worker_factory=None):
        self.config = config
        self.chain_reader = chain_reader or V2ChainReader(config)
        self.store = idempotency_store or IdempotencyStore(config.database_path)
        self.worker_factory = worker_factory or self._make_worker
        from .lifecycle import BatchLifecycle
        self.lifecycle = BatchLifecycle(config)

    def _make_worker(self):
        client = EzklWorkerClient(
            artifact_root=self.config.artifact_root,
            python_executable=self.config.worker_python,
            timeout_seconds=self.config.worker_timeout_seconds,
        )
        return EZKLProofProvider(client=client, work_dir=self.config.artifact_root, manifest_path=self.config.manifest_path)

    def prepare(self, payload: Any) -> tuple[dict, bool]:
        key, proofs, intents = self._parse_request(payload)
        request_digest = hashlib.sha256(canonical_json(payload)).hexdigest()
        attempt_batch_id = _hex32(keccak(encode(
            ["bytes32", "bytes32", "bytes32"],
            [keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_BATCH_ID_V2"), keccak(text=key), bytes.fromhex(request_digest)],
        )))
        now_wall = int(time.time())
        claimed = False
        try:
            claim, cached = self.store.claim(key, request_digest, now_wall)
            if claim == "CACHED":
                return cached, True
            claimed = True
            self.lifecycle.start_attempt(key, request_digest)
            response = self._prepare_owner(key, request_digest, proofs, intents)
            return response, False
        except Exception as exc:
            if claimed:
                self.store.release(key, request_digest)
                failure = exc.code if isinstance(exc, PrivateSettlementError) else "INTERNAL_ERROR"
                self.lifecycle.attempt_state(key, "REJECTED", failure)
            if isinstance(exc, PrivateSettlementError):
                failure_stage, error_code = exc.stage, exc.code
            else:
                failure_stage, error_code = "internal", "INTERNAL_ERROR"
            logger.warning("private_settlement_audit", extra={
                "phase": failure_stage, "batch_id": attempt_batch_id,
                "request_digest": "0x" + request_digest,
                "intent_ids": [row.get("intentId") for row in intents if isinstance(row.get("intentId"), str)],
                "error_code": error_code,
            })
            raise

    def _parse_request(self, payload: Any) -> tuple[str, list[str], list[dict]]:
        if not isinstance(payload, dict) or set(payload) != REQUEST_KEYS:
            raise PrivateSettlementError("REQUEST_SCHEMA_INVALID", "request", 400)
        key = payload.get("idempotencyKey")
        rows = payload.get("intents")
        if not isinstance(key, str) or not 8 <= len(key) <= 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for c in key):
            raise PrivateSettlementError("IDEMPOTENCY_KEY_INVALID", "request", 400)
        if not isinstance(rows, list) or not 3 <= len(rows) <= 8:
            raise PrivateSettlementError("INTENT_COUNT_INVALID", "request", 400)
        proofs, intents = [], []
        for row in rows:
            if not isinstance(row, dict) or set(row) != ITEM_KEYS:
                raise PrivateSettlementError("INTENT_PROOF_SCHEMA_INVALID", "request", 400)
            intent = row["intent"]
            if not isinstance(intent, dict) or set(intent) != set(INTENT_FIELDS):
                raise PrivateSettlementError("INTENT_SCHEMA_INVALID", "request", 400)
            # Preserve exact uint256 values from browser wallets, which must send
            # decimal strings because JavaScript Number cannot represent uint256.
            intent = dict(intent)
            for field in INTENT_FIELDS:
                value = intent[field]
                if field == "side":
                    continue
                if isinstance(value, str) and value.isascii() and value.isdecimal():
                    intent[field] = int(value)
            proof_hex = row["proofHex"]
            if not isinstance(proof_hex, str):
                raise PrivateSettlementError("PROOF_ENCODING_INVALID", "proof_verify", 422)
            raw = proof_hex.removeprefix("0x")
            if len(raw) == 0 or len(raw) % 2 or len(raw) // 2 > self.config.max_proof_bytes:
                raise PrivateSettlementError("PROOF_ENCODING_INVALID", "proof_verify", 422)
            try:
                proofs.append(bytes.fromhex(raw))
            except ValueError:
                raise PrivateSettlementError("PROOF_ENCODING_INVALID", "proof_verify", 422) from None
            intents.append(dict(intent, _signature=row["signature"]))
        return key, proofs, intents

    def _prepare_owner(self, key: str, request_digest: str, proofs: list[bytes], intents: list[dict]) -> dict:
        try:
            manifest_path = resolve_within(self.config.artifact_root, self.config.manifest_path, must_exist=True)
            manifest = load_and_validate_manifest(manifest_path, expected_circuit=CIRCUIT_VERSION, expected_model=MODEL_VERSION)
        except Exception:
            raise PrivateSettlementError("EZKL_ARTIFACT_MISMATCH", "artifact_config", 503) from None
        try:
            settings_path = manifest_path.parent / "settings.json"
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except Exception:
            raise PrivateSettlementError("EZKL_ARTIFACT_MISMATCH", "artifact_config", 503) from None
        run_args = settings.get("run_args") if isinstance(settings.get("run_args"), dict) else {}
        unsafe = settings.get("check_mode") == "UNSAFE" or run_args.get("check_mode") == "UNSAFE"
        if unsafe and not self.config.allow_unsafe_ezkl:
            raise PrivateSettlementError("UNSAFE_EZKL_DISABLED", "artifact_config", 503)

        try:
            chain = self.chain_reader.connect()
        except PrivateSettlementError:
            raise
        service_account = Account.from_key(self.config.service_private_key)
        service_address = Web3.to_checksum_address(service_account.address)
        if chain.chain_id != self.config.chain_id or chain.verifier_signer.lower() != service_address.lower():
            raise PrivateSettlementError("VERIFIER_CHAIN_CONFIG_MISMATCH", "chain_config", 409)
        expected_pair = compute_pair_id(chain.chain_id, self.config.base_token, self.config.quote_token)
        if chain.pair_id.lower() != expected_pair.lower():
            raise PrivateSettlementError("V2_PAIR_CONFIG_MISMATCH", "chain_config", 409)

        # Verify every genuine proof with the configured, manifest-pinned worker first.
        verified: list[dict] = []
        proof_ids: set[str] = set()
        for i, (intent, proof_bytes) in enumerate(zip(intents, proofs, strict=True)):
            proof_digest = _hex32(keccak(proof_bytes))
            if proof_digest in proof_ids:
                raise PrivateSettlementError("PROOF_REUSED_IN_BATCH", "proof_verify", 422)
            proof_ids.add(proof_digest)
            instances, signal, output_ints = decode_public_instances(proof_bytes, manifest_path)
            proof_hex = proof_bytes.hex()
            now_ms = int(time.time() * 1000)
            unique = hashlib.sha256(f"{key}:{i}:{proof_digest}".encode()).hexdigest()
            public_inputs = tuple(instances)
            witness_commitment = hashlib.sha256(proof_bytes).hexdigest()
            receipt = ProofReceipt(
                provider="ezkl", proof=proof_hex, proof_ref=None, public_inputs=public_inputs,
                witness_commitment=witness_commitment, model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
                task_id="private-settlement-" + unique[:48], order_id=str(intent["intentId"]), nonce=unique,
                created_at=now_ms, expires_at=now_ms + 3_600_000, proof_digest=_proof_digest(proof_hex),
                metadata={"backend": "ezkl-worker", "artifact_manifest_digest": manifest.manifest_digest},
            )
            context = VerificationContext(
                task_id=receipt.task_id, order_id=receipt.order_id, witness_commitment=receipt.witness_commitment,
                public_inputs=receipt.public_inputs, model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION,
                nonce=receipt.nonce, expires_at=receipt.expires_at, now_ms=now_ms,
            )
            try:
                provider = self.worker_factory()
                result = provider.verify(receipt, context)
            except EzklWorkerError as exc:
                retryable = "TIMEOUT" in exc.code or "WORKER" in exc.code or exc.code == "EZKL_OUTPUT_MISSING"
                raise PrivateSettlementError(exc.code, "proof_verify", 422, retryable) from None
            except Exception:
                raise PrivateSettlementError("EZKL_WORKER_CRASH", "proof_verify", 503, True) from None
            if not result.valid:
                code = result.error_code or "EZKL_PROOF_INVALID"
                raise PrivateSettlementError(code, "proof_verify", 422, code.endswith("TIMEOUT") or "WORKER" in code)
            verified.append({
                "proofDigest": proof_digest,
                "instances": instances,
                "signal": signal,
                "outputInstances": output_ints,
                "workerEnvironmentDigest": str(result.metadata.get("worker_environment_digest", "")),
            })

        self.lifecycle.attempt_state(key, "MATCH_PENDING")
        # The timestamp is read after every worker returned success, and is a
        # chain time, so it cannot be ahead of the settlement chain clock.
        evidence_verified_at = self.chain_reader.connect().block_timestamp
        accepted, match_intents = self._check_signed_intents(intents, chain, expected_pair)
        ordered = sorted(zip(accepted, verified, match_intents, strict=True),
                         key=lambda row: bytes.fromhex(row[0]["intentId"].removeprefix("0x")))
        accepted = [row[0] for row in ordered]
        verified = [row[1] for row in ordered]
        match_intents = [row[2] for row in ordered]
        if len({item["owner"].lower() for item in accepted}) != len(accepted):
            raise PrivateSettlementError("DUPLICATE_OWNER_INTENT", "intent_check")
        for intent, evidence in zip(accepted, verified, strict=True):
            expected_signal = 1 if intent["side"] == 0 else 2
            if evidence["signal"] != expected_signal:
                raise PrivateSettlementError("SIGNAL_SIDE_MISMATCH", "intent_check")
        initial_now = chain.block_timestamp
        batch_deadline = min(initial_now + self.config.batch_ttl_seconds, min(row["deadline"] for row in accepted))
        if batch_deadline <= initial_now:
            raise PrivateSettlementError("INTENT_EXPIRED", "intent_check")

        batch_id = _hex32(keccak(encode(
            ["bytes32", "bytes32", "bytes32"],
            [keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_BATCH_ID_V2"), keccak(text=key), bytes.fromhex(request_digest)],
        )))
        for row in accepted:
            row["_batch_id"] = batch_id

        evidence_rows: list[dict] = []
        check_rows: list[dict] = []
        verifier_sources = (
            Path(__file__).resolve().parents[1] / "privacy" / "ezkl_worker.py",
            Path(__file__).resolve().parents[1] / "privacy" / "ezkl_worker_client.py",
            Path(__file__).resolve().parents[1] / "privacy" / "proof_provider.py",
            Path(__file__).resolve().parents[1] / "privacy" / "ezkl_artifacts.py",
            Path(__file__).resolve(),
        )
        worker_hash = _hex32(keccak(canonical_json({path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in verifier_sources})))
        circuit_hash = _hex32(keccak(text=CIRCUIT_VERSION))
        model_hash = _hex32(keccak(text=MODEL_VERSION))
        expiry = batch_deadline + self.config.permit_grace_seconds
        if expiry > UINT64_MAX:
            raise PrivateSettlementError("DEADLINE_RANGE_INVALID", "intent_check")
        for intent, verified_row in zip(accepted, verified, strict=True):
            verified_at = evidence_verified_at
            verification_record = {
                "status": "SUCCEEDED", "proofDigest": verified_row["proofDigest"],
                "manifestDigest": "0x" + manifest.manifest_digest, "signal": verified_row["signal"],
                "verifiedAt": verified_at, "workerEnvironmentDigest": verified_row["workerEnvironmentDigest"],
            }
            evidence_rows.append({
                "intentId": intent["intentId"], "proofDigest": verified_row["proofDigest"],
                "manifestDigest": "0x" + manifest.manifest_digest, "circuitVersionHash": circuit_hash,
                "modelVersionHash": model_hash,
                "publicInstancesDigest": _hex32(keccak(encode(["bytes32[]"], [[v.to_bytes(32, "big") for v in verified_row["instances"]]]))),
                "signal": verified_row["signal"], "verifierBuildHash": worker_hash,
                "verificationRecordDigest": _hex32(keccak(canonical_json(verification_record))),
                "verifiedAt": verified_at, "expiresAt": expiry,
            })
        evidence_by_id = {row["intentId"]: row for row in evidence_rows}
        for intent, verified_row in zip(accepted, verified, strict=True):
            check_rows.append({
                "intentId": intent["intentId"], "intentDigest": intent["_digest"],
                "proofEvidenceDigest": _hex32(proof_evidence_leaf(evidence_by_id[intent["intentId"]])),
                "recoveredSigner": intent["owner"], "signal": verified_row["signal"], "side": intent["side"],
                "quantityBaseAtoms": intent["quantityBaseAtoms"],
                "limitPriceQuoteAtomsPerBaseAtom": intent["limitPriceQuoteAtomsPerBaseAtom"],
                "nonce": intent["nonce"], "intentDeadline": intent["deadline"],
                "policyHash": intent["policyHash"], "policyVersionHash": self.config.policy_version_hash,
                "outcome": 1,
            })

        matcher_input = BatchInput(
            batch_id=batch_id, pair_id=expected_pair, base_token=Web3.to_checksum_address(self.config.base_token),
            quote_token=Web3.to_checksum_address(self.config.quote_token), base_decimals=8, quote_decimals=6,
            chain_id=chain.chain_id, settlement_contract=Web3.to_checksum_address(self.config.settlement_contract),
            now=initial_now, intents=tuple(match_intents),
        )
        try:
            match = match_batch(matcher_input)
        except (ValueError, OverflowError) as exc:
            raise PrivateSettlementError(str(exc), "matching", 422) from None
        if not match.fills:
            raise PrivateSettlementError("NO_CROSS", "matching", 422)

        fill_rows = [{
            "batchId": batch_id, "fillIndex": row.fill_index, "buyIntentId": row.buy_intent_id,
            "sellIntentId": row.sell_intent_id, "quantityBaseAtoms": row.quantity_base_atoms,
            "priceQuoteAtomsPerBaseAtom": row.price_quote_atoms_per_base_atom,
            "quoteAmountAtoms": row.quote_amount_atoms,
        } for row in match.fills]
        fill_leaves = [fill_leaf(
            row["batchId"], row["fillIndex"], row["buyIntentId"], row["sellIntentId"],
            row["quantityBaseAtoms"], row["priceQuoteAtomsPerBaseAtom"], row["quoteAmountAtoms"],
        ) for row in fill_rows]
        fills_hash = _hex32(fills_root(fill_leaves))
        intent_digests = {row["intentId"]: row["_digest"] for row in accepted}
        intent_root_hash = _hex32(intent_root(intent_digests))
        proof_root = _hex32(ordered_record_root(evidence_rows, proof_evidence_leaf))
        check_root = _hex32(ordered_record_root(check_rows, intent_check_leaf))
        batch = {
            "batchId": batch_id, "pairId": expected_pair,
            "baseToken": Web3.to_checksum_address(self.config.base_token),
            "quoteToken": Web3.to_checksum_address(self.config.quote_token),
            "clearingPriceQuoteAtomsPerBaseAtom": match.clearing_price_quote_atoms_per_base_atom,
            "totalBaseAtoms": match.total_base_atoms, "fillsHash": fills_hash,
            "intentRoot": intent_root_hash, "proofEvidenceRoot": proof_root,
            "intentCheckRoot": check_root, "deadline": batch_deadline,
            "matcherVersion": _hex32(keccak(text=MATCHER_VERSION)),
        }
        batch_hash = digest("BatchV2", batch, chain_id=chain.chain_id, verifying_contract=self.config.settlement_contract)

        # Proof verification is isolated but can take seconds; always use a fresh
        # contract read to avoid signing under a verifier epoch that was rotated meanwhile.
        fresh_chain = self.chain_reader.connect()
        if (fresh_chain.chain_id != chain.chain_id or fresh_chain.pair_id.lower() != chain.pair_id.lower()
                or fresh_chain.verifier_epoch != chain.verifier_epoch
                or fresh_chain.verifier_signer.lower() != service_address.lower()):
            raise PrivateSettlementError("VERIFIER_EPOCH_CHANGED", "permit", 409, True)
        chain = fresh_chain
        permit_now = chain.block_timestamp
        if permit_now >= batch_deadline:
            raise PrivateSettlementError("BATCH_EXPIRED_DURING_VERIFICATION", "permit", 409, True)
        for intent in accepted:
            if chain.contract.functions.usedIntentNonce(intent["owner"], intent["nonce"]).call():
                raise PrivateSettlementError("INTENT_NONCE_ALREADY_USED", "permit", 409)
        # Reject a persisted proof-to-intent conflict before constructing a
        # signer authorization. `complete` rechecks atomically against races.
        self.store.check_bindings(evidence_rows, accepted, permit_now)
        approval_rows = self._allocations(accepted, fill_rows, fill_leaves, batch_hash, batch_deadline, chain)
        permit_nonce = int(batch_id, 16)
        while chain.contract.functions.usedPermitNonce(service_address, permit_nonce).call():
            permit_nonce = (permit_nonce + 1) & UINT256_MAX
        permit = {
            "batchHash": batch_hash, "proofEvidenceRoot": proof_root, "intentCheckRoot": check_root,
            "policyHash": self.config.policy_hash, "verifierEpoch": chain.verifier_epoch,
            "permitNonce": permit_nonce, "issuedAt": permit_now, "deadline": expiry,
        }
        permit_digest = digest("BatchPermitV2", permit, chain_id=chain.chain_id, verifying_contract=self.config.settlement_contract)
        signature = "0x" + Account.sign_message(
            _typed_message("BatchPermitV2", permit, chain.chain_id, self.config.settlement_contract),
            private_key=self.config.service_private_key,
        ).signature.hex()
        if Account.recover_message(_typed_message("BatchPermitV2", permit, chain.chain_id, self.config.settlement_contract), signature=bytes.fromhex(signature[2:])).lower() != service_address.lower():
            raise PrivateSettlementError("PERMIT_SIGNER_SELF_CHECK_FAILED", "permit", 500)

        response = {
            "status": "AWAITING_USER_ALLOCATION_SIGNATURES", "chainId": chain.chain_id,
            "settlementContract": Web3.to_checksum_address(self.config.settlement_contract),
            "artifactManifestDigest": "0x" + manifest.manifest_digest,
            "batch": batch, "batchHash": batch_hash, "fills": fill_rows,
            "proofEvidence": evidence_rows, "intentChecks": check_rows,
            "proofEvidenceRoot": proof_root, "intentCheckRoot": check_root,
            "allocations": approval_rows,
            "batchPermit": permit, "batchPermitDigest": permit_digest,
            "serviceSignature": signature, "verifierSigner": service_address,
            "verifierEpoch": chain.verifier_epoch,
            "proofClaim": "Real EZKL Bollinger signal verified off chain; intent association and policy checks are service-side application checks, not circuit constraints.",
        }
        lifecycle_record = {
            "batch": batch, "batchHash": batch_hash, "fills": fill_rows,
            "intents": [{"intent": {field: row[field] for field in INTENT_FIELDS}, "signature": row["_signature"]} for row in accepted],
            "proofEvidence": evidence_rows, "intentChecks": check_rows,
            "allocations": approval_rows, "batchPermit": permit, "serviceSignature": signature,
        }
        lifecycle_record["idempotencyKey"] = key
        self.store.complete(key, request_digest, response, evidence_rows, accepted, expiry, permit_now, lifecycle_record)
        logger.info("private_settlement_audit", extra={
            "phase": "permit_issued", "batch_id": batch_id, "batch_hash": batch_hash,
            "proof_root": proof_root, "check_root": check_root, "intent_ids": [row["intentId"] for row in accepted],
            "error_code": None,
        })
        return response

    def _check_signed_intents(self, intents: list[dict], chain: ChainSnapshot, expected_pair: str):
        accepted, matcher_rows = [], []
        sides = {0: "BUY", 1: "SELL"}
        for intent in intents:
            if not Web3.is_address(intent["owner"]):
                raise PrivateSettlementError("INTENT_OWNER_INVALID", "intent_check")
            for field in ("intentId", "pairId", "policyHash"):
                value = intent[field]
                if not isinstance(value, str) or len(value.removeprefix("0x")) != 64:
                    raise PrivateSettlementError("INTENT_HASH_FIELD_INVALID", "intent_check")
                try:
                    bytes.fromhex(value.removeprefix("0x"))
                except ValueError:
                    raise PrivateSettlementError("INTENT_HASH_FIELD_INVALID", "intent_check") from None
            owner = Web3.to_checksum_address(intent["owner"])
            if not Web3.is_address(intent["baseToken"]) or not Web3.is_address(intent["quoteToken"]):
                raise PrivateSettlementError("TOKEN_NOT_ALLOWED", "intent_check")
            if intent["baseToken"].lower() != self.config.base_token.lower() or intent["quoteToken"].lower() != self.config.quote_token.lower():
                raise PrivateSettlementError("TOKEN_NOT_ALLOWED", "intent_check")
            if intent["pairId"].lower() != expected_pair.lower() or intent["intentId"].lower() != derive_intent_id(owner, expected_pair, _u256(intent["nonce"], "INTENT_NONCE_INVALID")).lower():
                raise PrivateSettlementError("INTENT_ID_OR_PAIR_MISMATCH", "intent_check")
            for field in ("side", "quantityBaseAtoms", "limitPriceQuoteAtomsPerBaseAtom", "maxPayAtoms", "minReceiveAtoms", "nonce", "deadline"):
                _u256(intent[field], f"{field.upper()}_INVALID")
            if intent["side"] not in sides or intent["quantityBaseAtoms"] <= 0 or intent["limitPriceQuoteAtomsPerBaseAtom"] <= 0:
                raise PrivateSettlementError("INTENT_TERMS_INVALID", "intent_check")
            if intent["deadline"] > UINT64_MAX or intent["deadline"] <= chain.block_timestamp:
                raise PrivateSettlementError("INTENT_EXPIRED_OR_DEADLINE_INVALID", "intent_check")
            if intent["policyHash"].lower() != self.config.intent_policy_hash.lower():
                raise PrivateSettlementError("INTENT_POLICY_NOT_ALLOWED", "intent_check")
            digest_hex = digest("IntentV2", {key: intent[key] for key in INTENT_FIELDS}, chain_id=chain.chain_id, verifying_contract=self.config.settlement_contract)
            try:
                recovered = Account.recover_message(
                    _typed_message("IntentV2", {key: intent[key] for key in INTENT_FIELDS}, chain.chain_id, self.config.settlement_contract),
                    signature=bytes.fromhex(str(intent["_signature"]).removeprefix("0x")),
                )
            except Exception:
                raise PrivateSettlementError("INTENT_SIGNATURE_INVALID", "intent_check") from None
            if recovered.lower() != owner.lower():
                raise PrivateSettlementError("INTENT_SIGNATURE_INVALID", "intent_check")
            if chain.contract.functions.usedIntentNonce(owner, intent["nonce"]).call():
                raise PrivateSettlementError("INTENT_NONCE_ALREADY_USED", "intent_check", 409)
            clean = {key: intent[key] for key in INTENT_FIELDS}
            clean["owner"] = owner
            clean["_digest"] = digest_hex
            clean["_signature"] = intent["_signature"]
            accepted.append(clean)
            matcher_rows.append(MatchIntent(
                intent_id=clean["intentId"], owner=owner, side=sides[clean["side"]],
                quantity_base_atoms=clean["quantityBaseAtoms"],
                limit_price_quote_atoms_per_base_atom=clean["limitPriceQuoteAtomsPerBaseAtom"],
                max_pay_atoms=clean["maxPayAtoms"], min_receive_atoms=clean["minReceiveAtoms"],
                nonce=clean["nonce"], deadline=clean["deadline"],
            ))
        if sum(row["side"] == 0 for row in accepted) < 2 or sum(row["side"] == 1 for row in accepted) < 1:
            raise PrivateSettlementError("BATCH_REQUIRES_TWO_BUYERS_AND_SELLER", "intent_check")
        return accepted, matcher_rows

    def _allocations(self, intents: list[dict], fills: list[dict], leaves: list[bytes], batch_hash: str, batch_deadline: int, chain: ChainSnapshot):
        result = []
        for intent in sorted(intents, key=lambda row: bytes.fromhex(row["intentId"].removeprefix("0x"))):
            own = [i for i, fill in enumerate(fills) if fill["buyIntentId"] == intent["intentId"] or fill["sellIntentId"] == intent["intentId"]]
            base_debit = base_credit = quote_debit = quote_credit = 0
            for i in own:
                fill = fills[i]
                if fill["buyIntentId"] == intent["intentId"]:
                    base_credit += fill["quantityBaseAtoms"]
                    quote_debit += fill["quoteAmountAtoms"]
                else:
                    base_debit += fill["quantityBaseAtoms"]
                    quote_credit += fill["quoteAmountAtoms"]
            allocation_digest = _hex32(fills_root([leaves[i] for i in own]))
            nonce = int.from_bytes(keccak(encode(["bytes32", "address", "bytes32"], [bytes.fromhex(batch_hash[2:]), intent["owner"], keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_ALLOCATION_NONCE_V2")])), "big")
            while chain.contract.functions.usedAllocationNonce(intent["owner"], nonce).call():
                nonce = (nonce + 1) & UINT256_MAX
            result.append({
                "batchHash": batch_hash, "owner": intent["owner"], "allocationDigest": allocation_digest,
                "side": intent["side"], "baseDebitAtoms": base_debit, "baseCreditAtoms": base_credit,
                "quoteDebitAtoms": quote_debit, "quoteCreditAtoms": quote_credit,
                "maxPayAtoms": intent["maxPayAtoms"], "minReceiveAtoms": intent["minReceiveAtoms"],
                "nonce": nonce, "deadline": batch_deadline + self.config.permit_grace_seconds,
                "intentId": intent["intentId"],
            })
        return result
