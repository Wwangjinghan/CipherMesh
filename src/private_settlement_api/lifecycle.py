from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak
from web3 import Web3

from ..private_settlement.eip712 import DOMAIN_NAME, DOMAIN_VERSION, TYPES, digest
from .config import PrivateSettlementConfig
from .service import PrivateSettlementError, _hex32

STATES = {
    "PROOF_PENDING", "MATCH_PENDING", "REJECTED", "AWAITING_USER_SIGNATURES",
    "READY_TO_SUBMIT", "SUBMITTED", "MINED", "CONFIRMED", "FAILED_ONCHAIN",
    "EXPIRED", "CANCELLED",
}
TRANSITIONS = {
    "AWAITING_USER_SIGNATURES": {"READY_TO_SUBMIT", "EXPIRED", "CANCELLED"},
    "READY_TO_SUBMIT": {"SUBMITTED", "CONFIRMED", "EXPIRED", "CANCELLED"},
    "SUBMITTED": {"MINED", "CONFIRMED", "FAILED_ONCHAIN", "CANCELLED"},
    "MINED": {"CONFIRMED", "FAILED_ONCHAIN", "SUBMITTED"},
    "CONFIRMED": {"SUBMITTED"},  # short reorg window: provisional finality was lost
    "FAILED_ONCHAIN": {"SUBMITTED", "EXPIRED"},
}
DECLINE_TYPES = [{"name": "batchHash", "type": "bytes32"}, {"name": "owner", "type": "address"}, {"name": "deadline", "type": "uint256"}]


def expiry_error_code(timestamp: int, batch_deadline: int, permit_deadline: int) -> str | None:
    """Identify the expired signed object without collapsing distinct causes."""
    if timestamp >= batch_deadline:
        return "BATCH_EXPIRED"
    if timestamp >= permit_deadline:
        return "BATCH_PERMIT_EXPIRED"
    return None
SECP256K1_HALF_N = 0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _jsonable(value: Any):
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "hex") and not isinstance(value, str):
        try:
            return value.hex()
        except Exception:
            pass
    return value


def _valid_signature(signature: Any) -> bytes:
    if not isinstance(signature, str):
        raise PrivateSettlementError("ALLOCATION_SIGNATURE_INVALID", "allocation_signature")
    raw_text = signature.removeprefix("0x")
    try:
        raw = bytes.fromhex(raw_text)
    except ValueError:
        raise PrivateSettlementError("ALLOCATION_SIGNATURE_INVALID", "allocation_signature") from None
    if len(raw) != 65:
        raise PrivateSettlementError("ALLOCATION_SIGNATURE_INVALID", "allocation_signature")
    r, s, v = int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:64], "big"), raw[64]
    if r == 0 or s == 0 or s > SECP256K1_HALF_N or v not in (0, 1, 27, 28):
        raise PrivateSettlementError("ALLOCATION_SIGNATURE_INVALID", "allocation_signature")
    return raw


def ensure_schema(path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(p, timeout=30) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS private_settlement_attempts(
                idempotency_key TEXT PRIMARY KEY, request_digest TEXT NOT NULL,
                state TEXT NOT NULL, error_code TEXT, updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS private_settlement_batches(
                chain_id INTEGER NOT NULL, contract TEXT NOT NULL, batch_id TEXT NOT NULL,
                batch_hash TEXT NOT NULL, status TEXT NOT NULL, deadline INTEGER NOT NULL,
                permit_deadline INTEGER NOT NULL, record_json TEXT NOT NULL,
                created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
                error_code TEXT, tx_hash TEXT, tx_nonce INTEGER, signed_tx TEXT,
                receipt_status INTEGER, block_number INTEGER, block_hash TEXT,
                PRIMARY KEY(chain_id, contract, batch_id),
                UNIQUE(chain_id, contract, batch_hash)
            );
            CREATE TABLE IF NOT EXISTS private_settlement_allocations(
                chain_id INTEGER NOT NULL, contract TEXT NOT NULL, batch_id TEXT NOT NULL,
                owner TEXT NOT NULL, intent_id TEXT NOT NULL, intent_nonce TEXT NOT NULL,
                allocation_nonce TEXT NOT NULL, allocation_json TEXT NOT NULL,
                signature TEXT, signed_at INTEGER, declined INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(chain_id, contract, batch_id, owner),
                FOREIGN KEY(chain_id, contract, batch_id) REFERENCES private_settlement_batches(chain_id, contract, batch_id)
            );
            CREATE TABLE IF NOT EXISTS private_settlement_lifecycle_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT, chain_id INTEGER NOT NULL,
                contract TEXT NOT NULL, batch_id TEXT NOT NULL, from_state TEXT,
                to_state TEXT NOT NULL, source TEXT NOT NULL, detail_json TEXT,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS private_settlement_lifecycle_batch_idx
                ON private_settlement_lifecycle_events(chain_id, contract, batch_id, id);
            CREATE TABLE IF NOT EXISTS private_settlement_index_events(
                chain_id INTEGER NOT NULL, contract TEXT NOT NULL, tx_hash TEXT NOT NULL,
                log_index INTEGER NOT NULL, block_number INTEGER NOT NULL, block_hash TEXT NOT NULL,
                event_name TEXT NOT NULL, args_json TEXT NOT NULL,
                subject_owner TEXT, subject_nonce TEXT, canonical INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY(chain_id, contract, tx_hash, log_index)
            );
            CREATE INDEX IF NOT EXISTS private_settlement_chain_history_owner_idx
                ON private_settlement_index_events(chain_id, contract, subject_owner, canonical, block_number);
            CREATE TABLE IF NOT EXISTS private_settlement_index_blocks(
                chain_id INTEGER NOT NULL, contract TEXT NOT NULL, block_number INTEGER NOT NULL,
                block_hash TEXT NOT NULL, PRIMARY KEY(chain_id, contract, block_number)
            );
            CREATE TABLE IF NOT EXISTS private_settlement_index_cursor(
                chain_id INTEGER NOT NULL, contract TEXT NOT NULL, start_block INTEGER NOT NULL,
                next_block INTEGER NOT NULL, last_block INTEGER, last_hash TEXT,
                PRIMARY KEY(chain_id, contract)
            );
            PRAGMA user_version = 1;
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(private_settlement_batches)")}
        if "idempotency_key" not in columns:
            db.execute("ALTER TABLE private_settlement_batches ADD COLUMN idempotency_key TEXT")


class BatchLifecycle:
    """SQLite lifecycle plus the permissionless V2 read/submit/event-index boundary."""

    def __init__(self, config: PrivateSettlementConfig):
        self.config = config
        self.path = config.database_path
        ensure_schema(self.path)
        self.abi = json.loads((Path(__file__).with_name("abi_v2.json")).read_text(encoding="utf-8"))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def start_attempt(self, key: str, request_digest: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO private_settlement_attempts VALUES(?,?,?,?,?) ON CONFLICT(idempotency_key) DO UPDATE SET request_digest=excluded.request_digest,state='PROOF_PENDING',error_code=NULL,updated_at=excluded.updated_at",
                       (key, request_digest, "PROOF_PENDING", None, int(time.time())))

    def attempt_state(self, key: str, state: str, error_code: str | None = None) -> None:
        with self.connect() as db:
            db.execute("UPDATE private_settlement_attempts SET state=?,error_code=?,updated_at=? WHERE idempotency_key=?",
                       (state, error_code, int(time.time()), key))

    def request_status(self, key: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT state,error_code,updated_at FROM private_settlement_attempts WHERE idempotency_key=?", (key,)).fetchone()
        if not row:
            raise PrivateSettlementError("REQUEST_NOT_FOUND", "request_query", 404)
        return {"idempotencyKey": key, "status": row["state"], "errorCode": row["error_code"],
                "updatedAt": row["updated_at"], "source": "service_record"}

    @staticmethod
    def persist_prepared(db, chain_id: int, contract: str, record: dict, now: int) -> None:
        batch = record["batch"]
        batch_id = batch["batchId"].lower()
        db.execute("INSERT INTO private_settlement_batches(chain_id,contract,batch_id,batch_hash,status,deadline,permit_deadline,record_json,created_at,updated_at,idempotency_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (chain_id, contract.lower(), batch_id, record["batchHash"].lower(), "AWAITING_USER_SIGNATURES",
                    batch["deadline"], record["batchPermit"]["deadline"], _canonical(record), now, now, record.get("idempotencyKey")))
        intent_by_id = {row["intent"]["intentId"].lower(): row for row in record["intents"]}
        for allocation in record["allocations"]:
            intent = intent_by_id[allocation["intentId"].lower()]
            db.execute("INSERT INTO private_settlement_allocations(chain_id,contract,batch_id,owner,intent_id,intent_nonce,allocation_nonce,allocation_json) VALUES(?,?,?,?,?,?,?,?)",
                       (chain_id, contract.lower(), batch_id, allocation["owner"].lower(), allocation["intentId"].lower(),
                        str(intent["intent"]["nonce"]), str(allocation["nonce"]), _canonical(allocation)))
        db.execute("INSERT INTO private_settlement_lifecycle_events(chain_id,contract,batch_id,from_state,to_state,source,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                   (chain_id, contract.lower(), batch_id, None, "AWAITING_USER_SIGNATURES", "service", "{}", now))

    def _get(self, batch_id: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                             (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
        if not row:
            raise PrivateSettlementError("BATCH_NOT_FOUND", "batch_query", 404)
        return dict(row)

    def _load_record(self, row: dict) -> dict:
        record = json.loads(row["record_json"])
        record["status"] = row["status"]
        record["errorCode"] = row["error_code"]
        record["txHash"] = row["tx_hash"]
        record["receiptStatus"] = row["receipt_status"]
        record["blockNumber"] = row["block_number"]
        record["blockHash"] = row["block_hash"]
        return record

    def _transition(self, batch_id: str, target: str, *, error_code: str | None = None,
                    source: str = "service", detail: dict | None = None) -> None:
        if target not in STATES:
            raise ValueError("UNKNOWN_BATCH_STATE")
        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                             (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
            if row is None:
                db.rollback()
                raise PrivateSettlementError("BATCH_NOT_FOUND", "batch_query", 404)
            current = row["status"]
            if target != current and target not in TRANSITIONS.get(current, set()):
                db.rollback()
                raise PrivateSettlementError("INVALID_BATCH_STATE_TRANSITION", "batch_state", 409)
            if target != current or error_code:
                db.execute("UPDATE private_settlement_batches SET status=?,error_code=?,updated_at=? WHERE chain_id=? AND contract=? AND batch_id=?",
                           (target, error_code, now, self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))
                db.execute("INSERT INTO private_settlement_lifecycle_events(chain_id,contract,batch_id,from_state,to_state,source,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                           (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), current, target, source, _canonical(detail or {}), now))
            db.commit()

    def _allocations(self, batch_id: str):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=? ORDER BY intent_id",
                              (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchall()
        return [dict(row) for row in rows]

    def allocation_package(self, batch_id: str, owner: str) -> dict:
        row = self._get(batch_id)
        self.refresh(row)
        row = self._get(batch_id)
        if row["status"] in ("EXPIRED", "CANCELLED"):
            raise PrivateSettlementError("BATCH_NOT_SIGNABLE", "allocation_query", 409)
        with self.connect() as db:
            allocation = db.execute("SELECT * FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=? AND owner=?",
                                    (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), owner.lower())).fetchone()
        if not allocation:
            raise PrivateSettlementError("BATCH_PARTICIPANT_NOT_FOUND", "allocation_query", 404)
        record = json.loads(row["record_json"])
        own_intent_row = next((item for item in record["intents"]
                               if item["intent"]["owner"].lower() == owner.lower()), None)
        if own_intent_row is None:
            raise PrivateSettlementError("BATCH_PARTICIPANT_NOT_FOUND", "allocation_query", 404)
        own_intent = own_intent_row["intent"]
        own_fills = [fill for fill in record["fills"]
                     if fill["buyIntentId"].lower() == own_intent["intentId"].lower()
                     or fill["sellIntentId"].lower() == own_intent["intentId"].lower()]
        filled = sum(int(fill["quantityBaseAtoms"]) for fill in own_fills)
        private_allocation = {
            "intentId": own_intent["intentId"], "side": "BUY" if int(own_intent["side"]) == 0 else "SELL",
            "originalQuantityBaseAtoms": int(own_intent["quantityBaseAtoms"]),
            "filledQuantityBaseAtoms": filled,
            "unfilledQuantityBaseAtoms": int(own_intent["quantityBaseAtoms"]) - filled,
            "limitPriceQuoteAtomsPerBaseAtom": int(own_intent["limitPriceQuoteAtomsPerBaseAtom"]),
            "clearingPriceQuoteAtomsPerBaseAtom": int(record["batch"]["clearingPriceQuoteAtomsPerBaseAtom"]),
            "maxPayAtoms": int(own_intent["maxPayAtoms"]),
            "minReceiveAtoms": int(own_intent["minReceiveAtoms"]),
            "fills": [{"quantityBaseAtoms": int(fill["quantityBaseAtoms"]),
                       "priceQuoteAtomsPerBaseAtom": int(fill["priceQuoteAtomsPerBaseAtom"]),
                       "quoteAmountAtoms": int(fill["quoteAmountAtoms"])} for fill in own_fills],
        }
        stored_approval = json.loads(allocation["allocation_json"])
        approval = {field["name"]: stored_approval[field["name"]] for field in TYPES["UserAllocationApprovalV2"]}
        # JSON numbers above 2^53 lose precision in browsers. Serve every EIP-712
        # uint as a decimal string so MetaMask receives the exact frozen value.
        uint_fields = {field["name"] for field in TYPES["UserAllocationApprovalV2"]
                       if field["type"].startswith("uint")}
        approval_for_json = {key: str(value) if key in uint_fields else value
                             for key, value in approval.items()}
        private_for_json = {key: str(value) if key.endswith("Atoms") or key in (
            "limitPriceQuoteAtomsPerBaseAtom", "clearingPriceQuoteAtomsPerBaseAtom") else value
                            for key, value in private_allocation.items()}
        private_for_json["fills"] = [{key: str(value) if key.endswith("Atoms") or key == "priceQuoteAtomsPerBaseAtom" else value
                                       for key, value in fill.items()} for fill in private_allocation["fills"]]
        self._verify_alloc_message(record, approval)
        domain = {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": self.config.chain_id,
                  "verifyingContract": self.config.settlement_contract}
        return {
            "batchId": batch_id, "batchHash": record["batchHash"], "owner": owner,
            "status": row["status"], "allocation": approval_for_json, "privateAllocation": private_for_json,
            "signature": allocation["signature"],
            "allocationTypedData": {"domain": domain, "primaryType": "UserAllocationApprovalV2",
                                     "types": {"EIP712Domain": [
                                         {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                         {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"}],
                                               "UserAllocationApprovalV2": TYPES["UserAllocationApprovalV2"]}, "message": approval_for_json},
            "declineTypedData": {"domain": domain, "primaryType": "BatchDeclineV2",
                                 "types": {"EIP712Domain": [
                                     {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                     {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"}],
                                           "BatchDeclineV2": DECLINE_TYPES},
                                 "message": {"batchHash": record["batchHash"], "owner": owner,
                                             "deadline": str(record["batch"]["deadline"])}},
        }

    def _verify_alloc_message(self, record: dict, approval: dict) -> str:
        expected_hash = digest("BatchV2", record["batch"], chain_id=self.config.chain_id,
                               verifying_contract=self.config.settlement_contract)
        if expected_hash.lower() != record["batchHash"].lower() or approval["batchHash"].lower() != expected_hash.lower():
            raise PrivateSettlementError("PERSISTED_BATCH_DIGEST_MISMATCH", "allocation_signature", 409)
        return digest("UserAllocationApprovalV2", approval, chain_id=self.config.chain_id,
                      verifying_contract=self.config.settlement_contract)

    def submit_allocation_signature(self, batch_id: str, owner: str, signature: str) -> dict:
        raw = _valid_signature(signature)
        package = self.allocation_package(batch_id, owner)
        if package["status"] != "AWAITING_USER_SIGNATURES":
            if package["signature"] and package["signature"].lower() == signature.lower():
                return self.status(batch_id)
            raise PrivateSettlementError("BATCH_NOT_AWAITING_SIGNATURES", "allocation_signature", 409)
        approval = package["allocation"]
        typed = {"types": package["allocationTypedData"]["types"], "primaryType": "UserAllocationApprovalV2",
                 "domain": package["allocationTypedData"]["domain"], "message": approval}
        try:
            recovered = Account.recover_message(encode_typed_data(full_message=typed), signature=raw)
        except Exception:
            raise PrivateSettlementError("ALLOCATION_SIGNATURE_INVALID", "allocation_signature") from None
        if recovered.lower() != owner.lower():
            raise PrivateSettlementError("ALLOCATION_SIGNER_MISMATCH", "allocation_signature", 403)
        now = int(time.time())
        row = self._get(batch_id)
        self.refresh(row)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            batch = db.execute("SELECT status,deadline FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                               (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
            if not batch or batch["status"] != "AWAITING_USER_SIGNATURES":
                db.rollback()
                raise PrivateSettlementError("BATCH_NOT_AWAITING_SIGNATURES", "allocation_signature", 409)
            if batch["deadline"] <= self.chain_timestamp():
                db.rollback()
                self._transition(batch_id, "EXPIRED", error_code="BATCH_EXPIRED")
                raise PrivateSettlementError("BATCH_EXPIRED", "allocation_signature", 409)
            current = db.execute("SELECT signature,declined FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=? AND owner=?",
                                  (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), owner.lower())).fetchone()
            if current is None:
                db.rollback()
                raise PrivateSettlementError("BATCH_PARTICIPANT_NOT_FOUND", "allocation_signature", 404)
            if current["declined"]:
                db.rollback()
                raise PrivateSettlementError("ALLOCATION_DECLINED", "allocation_signature", 409)
            if current["signature"]:
                db.rollback()
                if current["signature"].lower() == signature.lower():
                    return self.status(batch_id)
                raise PrivateSettlementError("ALLOCATION_ALREADY_SIGNED", "allocation_signature", 409)
            db.execute("UPDATE private_settlement_allocations SET signature=?,signed_at=? WHERE chain_id=? AND contract=? AND batch_id=? AND owner=?",
                       ("0x" + raw.hex(), now, self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), owner.lower()))
            remaining = db.execute("SELECT COUNT(*) AS n FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=? AND (signature IS NULL OR declined=1)",
                                   (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()["n"]
            if remaining == 0:
                db.execute("UPDATE private_settlement_batches SET status='READY_TO_SUBMIT',updated_at=? WHERE chain_id=? AND contract=? AND batch_id=?",
                           (now, self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))
                db.execute("INSERT INTO private_settlement_lifecycle_events(chain_id,contract,batch_id,from_state,to_state,source,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                           (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), "AWAITING_USER_SIGNATURES", "READY_TO_SUBMIT", "wallet_signatures", "{}", now))
            db.commit()
        return self.status(batch_id)

    def decline(self, batch_id: str, owner: str, deadline: int, signature: str) -> dict:
        raw = _valid_signature(signature)
        row = self._get(batch_id)
        record = json.loads(row["record_json"])
        if row["status"] != "AWAITING_USER_SIGNATURES" or deadline != record["batch"]["deadline"]:
            raise PrivateSettlementError("BATCH_NOT_DECLINABLE", "decline", 409)
        if deadline <= self.chain_timestamp():
            self._transition(batch_id, "EXPIRED", error_code="BATCH_EXPIRED")
            raise PrivateSettlementError("BATCH_EXPIRED", "decline", 409)
        typed = {"types": {"EIP712Domain": [
                     {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                     {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"}],
                     "BatchDeclineV2": DECLINE_TYPES}, "primaryType": "BatchDeclineV2",
                 "domain": {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": self.config.chain_id,
                            "verifyingContract": self.config.settlement_contract},
                 "message": {"batchHash": record["batchHash"], "owner": owner, "deadline": deadline}}
        try:
            recovered = Account.recover_message(encode_typed_data(full_message=typed), signature=raw)
        except Exception:
            raise PrivateSettlementError("DECLINE_SIGNATURE_INVALID", "decline") from None
        if recovered.lower() != owner.lower():
            raise PrivateSettlementError("DECLINE_SIGNER_MISMATCH", "decline", 403)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            participant = db.execute("SELECT declined FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=? AND owner=?",
                                     (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), owner.lower())).fetchone()
            batch = db.execute("SELECT status FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                               (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
            if participant is None or not batch or batch["status"] != "AWAITING_USER_SIGNATURES":
                db.rollback()
                raise PrivateSettlementError("BATCH_NOT_DECLINABLE", "decline", 409)
            now = int(time.time())
            db.execute("UPDATE private_settlement_allocations SET declined=1 WHERE chain_id=? AND contract=? AND batch_id=? AND owner=?",
                       (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), owner.lower()))
            db.execute("UPDATE private_settlement_batches SET status='CANCELLED',error_code='USER_DECLINED',updated_at=? WHERE chain_id=? AND contract=? AND batch_id=?",
                       (now, self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))
            db.execute("INSERT INTO private_settlement_lifecycle_events(chain_id,contract,batch_id,from_state,to_state,source,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), batch["status"], "CANCELLED", "wallet_decline", _canonical({"owner": owner.lower()}), now))
            db.commit()
        return self.status(batch_id)

    def contract(self):
        w3 = Web3(Web3.HTTPProvider(self.config.rpc_url, request_kwargs={"timeout": 10}))
        if not w3.is_connected() or w3.eth.chain_id != self.config.chain_id:
            raise PrivateSettlementError("CHAIN_RPC_UNAVAILABLE", "chain_query", 503, True)
        return w3, w3.eth.contract(address=Web3.to_checksum_address(self.config.settlement_contract), abi=self.abi)

    def chain_timestamp(self) -> int:
        w3, _ = self.contract()
        return int(w3.eth.get_block("latest")["timestamp"])

    def _transition_unchecked(self, db, batch_id: str, current: str, target: str, error_code=None, source="chain", detail=None):
        if target != current and target not in TRANSITIONS.get(current, set()):
            return
        now = int(time.time())
        db.execute("UPDATE private_settlement_batches SET status=?,error_code=?,updated_at=? WHERE chain_id=? AND contract=? AND batch_id=?",
                   (target, error_code, now, self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))
        if target != current or error_code:
            db.execute("INSERT INTO private_settlement_lifecycle_events(chain_id,contract,batch_id,from_state,to_state,source,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), current, target, source, _canonical(detail or {}), now))

    def refresh(self, row: dict) -> None:
        status = row["status"]
        batch_id = row["batch_id"]
        w3, contract = self.contract()
        if status in ("AWAITING_USER_SIGNATURES", "READY_TO_SUBMIT"):
            timestamp = int(w3.eth.get_block("latest")["timestamp"])
            expiry_code = expiry_error_code(timestamp, row["deadline"], row["permit_deadline"])
            if expiry_code:
                self._transition(batch_id, "EXPIRED", error_code=expiry_code)
                return
            if int(contract.functions.batchStatus(batch_id).call()) != 0:
                # The public status slot alone is not an auditable receipt. Require its event.
                try:
                    event_logs = contract.events.BatchSettled().get_logs(
                        from_block=self.config.indexer_start_block or 0,
                        to_block="latest", argument_filters={"batchId": batch_id},
                    )
                except Exception:
                    event_logs = []
                if event_logs and w3.eth.block_number - int(event_logs[-1]["blockNumber"]) + 1 >= self.config.indexer_confirmations:
                    self._transition(batch_id, "CONFIRMED", source="chain_event", detail={
                        "txHash": Web3.to_hex(event_logs[-1]["transactionHash"]),
                        "blockNumber": int(event_logs[-1]["blockNumber"]),
                    })
                return
            for alloc in self._allocations(batch_id):
                owner = Web3.to_checksum_address(alloc["owner"])
                if contract.functions.usedIntentNonce(owner, int(alloc["intent_nonce"])).call():
                    self._transition(batch_id, "CANCELLED", error_code="CHAIN_INTENT_NONCE_UNAVAILABLE", source="chain_state")
                    return
                if contract.functions.usedAllocationNonce(owner, int(alloc["allocation_nonce"])).call():
                    self._transition(batch_id, "CANCELLED", error_code="CHAIN_ALLOCATION_NONCE_UNAVAILABLE", source="chain_state")
                    return
        if not row["tx_hash"]:
            return
        try:
            receipt = w3.eth.get_transaction_receipt(row["tx_hash"])
        except Exception:
            if status in ("MINED", "CONFIRMED", "FAILED_ONCHAIN"):
                self._transition(batch_id, "SUBMITTED", error_code="REORG_PENDING", source="reorg")
                with self.connect() as db:
                    db.execute("UPDATE private_settlement_batches SET receipt_status=NULL,block_number=NULL,block_hash=NULL WHERE chain_id=? AND contract=? AND batch_id=?",
                               (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))
            return
        latest = w3.eth.block_number
        confirmations = latest - int(receipt["blockNumber"]) + 1
        receipt_status = int(receipt["status"])
        target = "FAILED_ONCHAIN" if receipt_status == 0 else "MINED"
        code = "TX_REVERTED" if receipt_status == 0 else None
        has_event = False
        if receipt_status == 1:
            for log in receipt["logs"]:
                try:
                    parsed = contract.events.BatchSettled().process_log(log)
                    if Web3.to_hex(parsed["args"]["batchId"]).lower() == batch_id.lower():
                        has_event = True
                except Exception:
                    continue
            if not has_event or int(contract.functions.batchStatus(batch_id).call()) != 1:
                target, code = "FAILED_ONCHAIN", "CHAIN_RECEIPT_MISMATCH"
        if receipt_status == 1 and has_event and confirmations >= self.config.indexer_confirmations:
            target = "CONFIRMED"
        self._transition(batch_id, target, error_code=code, source="transaction_receipt",
                         detail={"txHash": row["tx_hash"], "receiptStatus": receipt_status, "confirmations": confirmations})
        with self.connect() as db:
            db.execute("UPDATE private_settlement_batches SET receipt_status=?,block_number=?,block_hash=?,signed_tx=CASE WHEN ? THEN NULL ELSE signed_tx END WHERE chain_id=? AND contract=? AND batch_id=?",
                       (receipt_status, int(receipt["blockNumber"]), Web3.to_hex(receipt["blockHash"]), int(target in ("CONFIRMED", "FAILED_ONCHAIN")),
                        self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))

    def status(self, batch_id: str) -> dict:
        row = self._get(batch_id)
        self.refresh(row)
        row = self._get(batch_id)
        signatures = self._allocations(batch_id)
        return {
            "batchId": row["batch_id"], "batchHash": row["batch_hash"],
            "status": row["status"], "errorCode": row["error_code"],
            "batchDeadline": row["deadline"], "permitDeadline": row["permit_deadline"],
            "signedCount": sum(bool(a["signature"]) for a in signatures),
            "requiredSignatureCount": len(signatures), "txHash": row["tx_hash"],
            "receiptStatus": row["receipt_status"], "blockNumber": row["block_number"],
            "blockHash": row["block_hash"], "events": self.batch_events(batch_id),
            "historySource": "service_state_plus_indexed_chain_events",
        }

    def _contract_values(self, record: dict):
        fields = {
            "BatchV2": ["batchId", "pairId", "baseToken", "quoteToken", "clearingPriceQuoteAtomsPerBaseAtom", "totalBaseAtoms", "fillsHash", "intentRoot", "proofEvidenceRoot", "intentCheckRoot", "deadline", "matcherVersion"],
            "IntentV2": ["intentId", "owner", "pairId", "baseToken", "quoteToken", "side", "quantityBaseAtoms", "limitPriceQuoteAtomsPerBaseAtom", "maxPayAtoms", "minReceiveAtoms", "nonce", "deadline", "policyHash"],
            "ProofEvidenceV2": ["intentId", "proofDigest", "manifestDigest", "circuitVersionHash", "modelVersionHash", "publicInstancesDigest", "signal", "verifierBuildHash", "verificationRecordDigest", "verifiedAt", "expiresAt"],
            "IntentCheckV2": ["intentId", "intentDigest", "proofEvidenceDigest", "recoveredSigner", "signal", "side", "quantityBaseAtoms", "limitPriceQuoteAtomsPerBaseAtom", "nonce", "intentDeadline", "policyHash", "policyVersionHash", "outcome"],
            "FillV2": ["batchId", "fillIndex", "buyIntentId", "sellIntentId", "quantityBaseAtoms", "priceQuoteAtomsPerBaseAtom", "quoteAmountAtoms"],
            "UserAllocationApprovalV2": ["batchHash", "owner", "allocationDigest", "side", "baseDebitAtoms", "baseCreditAtoms", "quoteDebitAtoms", "quoteCreditAtoms", "maxPayAtoms", "minReceiveAtoms", "nonce", "deadline"],
            "BatchPermitV2": ["batchHash", "proofEvidenceRoot", "intentCheckRoot", "policyHash", "verifierEpoch", "permitNonce", "issuedAt", "deadline"],
        }
        intents = sorted(record["intents"], key=lambda x: bytes.fromhex(x["intent"]["intentId"].removeprefix("0x")))
        by_id = {x["intentId"].lower(): x for x in record["proofEvidence"]}
        checks = {x["intentId"].lower(): x for x in record["intentChecks"]}
        allocs = {x["owner"].lower(): x for x in record["allocations"]}
        signatures = {x["owner"].lower(): x["signature"] for x in self._allocations(record["batch"]["batchId"]) if x["signature"]}
        def tup(obj, name):
            return tuple(obj[key] for key in fields[name])
        approvals = []
        alloc_sigs = []
        for item in intents:
            owner = item["intent"]["owner"].lower()
            approvals.append(tup(allocs[owner], "UserAllocationApprovalV2"))
            alloc_sigs.append(signatures[owner])
        args = (
            tup(record["batch"], "BatchV2"),
            [tup(item["intent"], "IntentV2") for item in intents],
            [item["signature"] for item in intents],
            [tup(by_id[item["intent"]["intentId"].lower()], "ProofEvidenceV2") for item in intents],
            [tup(checks[item["intent"]["intentId"].lower()], "IntentCheckV2") for item in intents],
            [tup(fill, "FillV2") for fill in record["fills"]], approvals, alloc_sigs,
            tup(record["batchPermit"], "BatchPermitV2"), record["serviceSignature"],
        )
        return args

    def calldata(self, batch_id: str) -> dict:
        row = self._get(batch_id)
        self.refresh(row)
        row = self._get(batch_id)
        if row["status"] not in ("READY_TO_SUBMIT", "SUBMITTED", "MINED", "CONFIRMED", "FAILED_ONCHAIN"):
            raise PrivateSettlementError("BATCH_NOT_SUBMITTABLE", "calldata", 409)
        record = json.loads(row["record_json"])
        expiry_code = expiry_error_code(self.chain_timestamp(), record["batch"]["deadline"], record["batchPermit"]["deadline"])
        if row["status"] == "FAILED_ONCHAIN" and expiry_code:
            self._transition(batch_id, "EXPIRED", error_code=expiry_code)
            raise PrivateSettlementError(expiry_code, "calldata", 409)
        args = self._contract_values(record)
        _, contract = self.contract()
        data = contract.functions.settleBatch(*args)._encode_transaction_data()
        return {"chainId": self.config.chain_id, "to": Web3.to_checksum_address(self.config.settlement_contract), "value": "0", "data": data,
                "batchId": batch_id, "batchHash": row["batch_hash"], "status": row["status"]}

    def record_wallet_transaction(self, batch_id: str, owner: str, tx_hash: str) -> dict:
        if not isinstance(tx_hash, str) or len(tx_hash.removeprefix("0x")) != 64:
            raise PrivateSettlementError("TX_HASH_INVALID", "wallet_submission", 400)
        try:
            bytes.fromhex(tx_hash.removeprefix("0x"))
        except ValueError:
            raise PrivateSettlementError("TX_HASH_INVALID", "wallet_submission", 400) from None
        row = self._get(batch_id)
        with self.connect() as db:
            participant = db.execute("SELECT 1 FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=? AND owner=?",
                                     (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), owner.lower())).fetchone()
        if not participant:
            raise PrivateSettlementError("BATCH_PARTICIPANT_NOT_FOUND", "wallet_submission", 403)
        if row["status"] in ("SUBMITTED", "MINED", "CONFIRMED", "FAILED_ONCHAIN") and row["tx_hash"] == tx_hash.lower():
            return self.status(batch_id)
        if row["status"] not in ("READY_TO_SUBMIT", "FAILED_ONCHAIN"):
            raise PrivateSettlementError("BATCH_NOT_SUBMITTABLE", "wallet_submission", 409)

        if row["status"] == "FAILED_ONCHAIN":
            record = json.loads(row["record_json"])
            expiry_code = expiry_error_code(self.chain_timestamp(), record["batch"]["deadline"], record["batchPermit"]["deadline"])
            if expiry_code:
                self._transition(batch_id, "EXPIRED", error_code=expiry_code)
                raise PrivateSettlementError(expiry_code, "wallet_submission", 409)

        w3, contract = self.contract()
        try:
            tx = w3.eth.get_transaction(tx_hash)
        except Exception:
            raise PrivateSettlementError("WALLET_TX_NOT_FOUND", "wallet_submission", 409, True) from None
        expected_to = Web3.to_checksum_address(self.config.settlement_contract)
        tx_to = tx.get("to")
        if not tx_to or tx_to.lower() != expected_to.lower() or tx.get("from", "").lower() != owner.lower() or int(tx.get("value", 0)) != 0:
            raise PrivateSettlementError("WALLET_TX_ENVELOPE_MISMATCH", "wallet_submission", 422)
        record = json.loads(row["record_json"])
        args = self._contract_values(record)
        expected_data = contract.functions.settleBatch(*args)._encode_transaction_data().lower()
        actual_data = Web3.to_hex(tx.get("input", tx.get("data", "0x"))).lower()
        if actual_data != expected_data:
            raise PrivateSettlementError("WALLET_TX_CALLDATA_MISMATCH", "wallet_submission", 422)

        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            fresh = db.execute("SELECT status,tx_hash FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                               (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
            if fresh["status"] == "SUBMITTED" and fresh["tx_hash"] == tx_hash.lower():
                db.commit()
                return self.status(batch_id)
            if fresh["status"] not in ("READY_TO_SUBMIT", "FAILED_ONCHAIN"):
                db.rollback()
                raise PrivateSettlementError("BATCH_SUBMISSION_RACE", "wallet_submission", 409, True)
            self._transition_unchecked(db, batch_id, fresh["status"], "SUBMITTED", source="wallet_submission",
                                       detail={"txHash": tx_hash.lower(), "owner": owner.lower()})
            db.execute("UPDATE private_settlement_batches SET tx_hash=?,tx_nonce=?,signed_tx=NULL,receipt_status=NULL,block_number=NULL,block_hash=NULL,updated_at=? WHERE chain_id=? AND contract=? AND batch_id=?",
                       (tx_hash.lower(), int(tx.get("nonce", 0)), now, self.config.chain_id,
                        self.config.settlement_contract.lower(), batch_id.lower()))
            db.commit()
        self.refresh(self._get(batch_id))
        return self.status(batch_id)

    def submit(self, batch_id: str) -> dict:
        if not self.config.operator_submission_enabled or not self.config.operator_private_key:
            raise PrivateSettlementError("OPERATOR_SUBMISSION_DISABLED", "submit", 403)
        row = self._get(batch_id)
        if row["tx_hash"]:
            self._broadcast_raw(row["tx_hash"], row["signed_tx"])
            self.refresh(row)
            return self.status(batch_id)
        self.refresh(row)
        row = self._get(batch_id)
        if row["status"] != "READY_TO_SUBMIT":
            raise PrivateSettlementError("BATCH_NOT_SUBMITTABLE", "submit", 409)
        w3, contract = self.contract()
        if int(contract.functions.batchStatus(batch_id).call()) != 0:
            raise PrivateSettlementError("BATCH_ALREADY_SETTLED_ONCHAIN", "submit", 409)
        record = json.loads(row["record_json"])
        timestamp = int(w3.eth.get_block("latest")["timestamp"])
        expiry_code = expiry_error_code(timestamp, record["batch"]["deadline"], record["batchPermit"]["deadline"])
        if expiry_code:
            self._transition(batch_id, "EXPIRED", error_code=expiry_code)
            raise PrivateSettlementError(expiry_code, "submit", 409)
        for item in record["intents"]:
            intent = item["intent"]
            if contract.functions.usedIntentNonce(intent["owner"], intent["nonce"]).call():
                self._transition(batch_id, "CANCELLED", error_code="CHAIN_INTENT_NONCE_UNAVAILABLE", source="chain_state")
                raise PrivateSettlementError("CHAIN_NONCE_UNAVAILABLE", "submit", 409)
        for allocation in record["allocations"]:
            if contract.functions.usedAllocationNonce(allocation["owner"], allocation["nonce"]).call():
                self._transition(batch_id, "CANCELLED", error_code="CHAIN_ALLOCATION_NONCE_UNAVAILABLE", source="chain_state")
                raise PrivateSettlementError("CHAIN_NONCE_UNAVAILABLE", "submit", 409)
        operator = Account.from_key(self.config.operator_private_key)
        if operator.address.lower() == Account.from_key(self.config.service_private_key).address.lower():
            raise PrivateSettlementError("OPERATOR_MUST_DIFFER_FROM_VERIFIER", "operator_config", 503)
        args = self._contract_values(record)
        nonce = w3.eth.get_transaction_count(operator.address, "pending")
        tx = contract.functions.settleBatch(*args).build_transaction({
            "from": operator.address, "nonce": nonce, "chainId": self.config.chain_id,
            "gas": self.config.operator_gas_limit, "gasPrice": w3.eth.gas_price,
        })
        signed = Account.sign_transaction(tx, self.config.operator_private_key)
        raw = signed.raw_transaction
        tx_hash = Web3.to_hex(signed.hash)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            fresh = db.execute("SELECT status,tx_hash FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                               (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
            if fresh["tx_hash"]:
                db.commit()
                return self.status(batch_id)
            if fresh["status"] != "READY_TO_SUBMIT":
                db.rollback()
                raise PrivateSettlementError("BATCH_NOT_SUBMITTABLE", "submit", 409)
            now = int(time.time())
            db.execute("UPDATE private_settlement_batches SET status='SUBMITTED',tx_hash=?,tx_nonce=?,signed_tx=?,updated_at=? WHERE chain_id=? AND contract=? AND batch_id=?",
                       (tx_hash.lower(), nonce, "0x" + raw.hex(), now, self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower()))
            db.execute("INSERT INTO private_settlement_lifecycle_events(chain_id,contract,batch_id,from_state,to_state,source,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower(), "READY_TO_SUBMIT", "SUBMITTED", "operator", _canonical({"txHash": tx_hash}), now))
            db.commit()
        self._broadcast_raw(tx_hash, "0x" + raw.hex())
        self.refresh(self._get(batch_id))
        return self.status(batch_id)

    def _broadcast_raw(self, tx_hash: str, signed_tx: str | None):
        if not signed_tx:
            return
        w3, _ = self.contract()
        try:
            w3.eth.send_raw_transaction(bytes.fromhex(signed_tx.removeprefix("0x")))
        except Exception:
            # Already known, mined, or a transport failure; receipt reconciliation
            # below is authoritative and a later retry can rebroadcast identically.
            pass

    def sync_indexer(self) -> dict:
        w3, contract = self.contract()
        latest = w3.eth.block_number
        safe = latest - self.config.indexer_confirmations + 1
        key = (self.config.chain_id, self.config.settlement_contract.lower())
        with self.connect() as db:
            cursor = db.execute("SELECT * FROM private_settlement_index_cursor WHERE chain_id=? AND contract=?", key).fetchone()
            if cursor is None:
                db.execute("INSERT INTO private_settlement_index_cursor(chain_id,contract,start_block,next_block) VALUES(?,?,?,?)",
                           (*key, self.config.indexer_start_block, self.config.indexer_start_block))
                next_block = self.config.indexer_start_block
                last_block = None
                last_hash = None
            else:
                next_block, last_block, last_hash = cursor["next_block"], cursor["last_block"], cursor["last_hash"]
            if last_block is not None:
                current_hash = Web3.to_hex(w3.eth.get_block(last_block)["hash"])
                if current_hash.lower() != last_hash.lower():
                    rewind = max(self.config.indexer_start_block, int(last_block) - self.config.reorg_window + 1)
                    db.execute("UPDATE private_settlement_index_events SET canonical=0 WHERE chain_id=? AND contract=? AND block_number>=?", (*key, rewind))
                    db.execute("DELETE FROM private_settlement_index_blocks WHERE chain_id=? AND contract=? AND block_number>=?", (*key, rewind))
                    next_block = rewind
                    last_block = None if rewind == self.config.indexer_start_block else rewind - 1
                    last_hash = None
                    db.execute("UPDATE private_settlement_index_cursor SET next_block=?,last_block=?,last_hash=? WHERE chain_id=? AND contract=?",
                               (next_block, last_block, last_hash, *key))
            start = next_block
        indexed = 0
        while start <= safe:
            end = min(safe, start + self.config.indexer_chunk_size - 1)
            found = []
            for name in ("BatchSettled", "FillSettled", "IntentNonceCancelled", "AllocationNonceCancelled", "VerifierSignerUpdated"):
                event = getattr(contract.events, name)()
                found.extend((name, item) for item in event.get_logs(from_block=start, to_block=end))
            found.sort(key=lambda row: (row[1]["blockNumber"], row[1]["logIndex"]))
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                for name, log in found:
                    args = _jsonable(dict(log["args"]))
                    owner = args.get("owner") if name in ("IntentNonceCancelled", "AllocationNonceCancelled") else None
                    nonce = str(args["nonce"]) if owner else None
                    db.execute("INSERT INTO private_settlement_index_events(chain_id,contract,tx_hash,log_index,block_number,block_hash,event_name,args_json,subject_owner,subject_nonce,canonical) VALUES(?,?,?,?,?,?,?,?,?,?,1) ON CONFLICT(chain_id,contract,tx_hash,log_index) DO UPDATE SET block_number=excluded.block_number,block_hash=excluded.block_hash,event_name=excluded.event_name,args_json=excluded.args_json,subject_owner=excluded.subject_owner,subject_nonce=excluded.subject_nonce,canonical=1",
                               (*key, Web3.to_hex(log["transactionHash"]).lower(), log["logIndex"], log["blockNumber"], Web3.to_hex(log["blockHash"]).lower(), name, _canonical(args), owner.lower() if owner else None, nonce))
                    indexed += 1
                    if name == "BatchSettled":
                        self._mark_indexed_confirmed(db, args)
                    elif name in ("IntentNonceCancelled", "AllocationNonceCancelled"):
                        self._apply_nonce_cancellation(db, name, owner, nonce)
                for number in range(start, end + 1):
                    block_hash = Web3.to_hex(w3.eth.get_block(number)["hash"]).lower()
                    db.execute("INSERT INTO private_settlement_index_blocks VALUES(?,?,?,?) ON CONFLICT(chain_id,contract,block_number) DO UPDATE SET block_hash=excluded.block_hash",
                               (*key, number, block_hash))
                last_hash = Web3.to_hex(w3.eth.get_block(end)["hash"]).lower()
                db.execute("UPDATE private_settlement_index_cursor SET next_block=?,last_block=?,last_hash=? WHERE chain_id=? AND contract=?",
                           (end + 1, end, last_hash, *key))
                db.commit()
            start = end + 1
        return {"chainId": self.config.chain_id, "contract": self.config.settlement_contract,
                "latestBlock": latest, "indexedThrough": max(safe, self.config.indexer_start_block - 1), "logsSeen": indexed}

    def _mark_indexed_confirmed(self, db, args: dict):
        bid = args["batchId"].lower()
        row = db.execute("SELECT status FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                         (self.config.chain_id, self.config.settlement_contract.lower(), bid)).fetchone()
        if row and row["status"] in ("READY_TO_SUBMIT", "SUBMITTED", "MINED"):
            self._transition_unchecked(db, bid, row["status"], "CONFIRMED", source="event_indexer",
                                       detail={"batchHash": args["batchHash"], "fillsHash": args["fillsHash"]})

    def _apply_nonce_cancellation(self, db, name: str, owner: str, nonce: str):
        col = "intent_nonce" if name == "IntentNonceCancelled" else "allocation_nonce"
        rows = db.execute(f"SELECT DISTINCT b.batch_id,b.status FROM private_settlement_batches b JOIN private_settlement_allocations a USING(chain_id,contract,batch_id) WHERE b.chain_id=? AND b.contract=? AND lower(a.owner)=? AND a.{col}=?",
                          (self.config.chain_id, self.config.settlement_contract.lower(), owner.lower(), nonce)).fetchall()
        for row in rows:
            if row["status"] in ("AWAITING_USER_SIGNATURES", "READY_TO_SUBMIT"):
                self._transition_unchecked(db, row["batch_id"], row["status"], "CANCELLED",
                                           error_code=f"CHAIN_{name.upper()}", source="event_indexer",
                                           detail={"owner": owner, "nonce": nonce})

    def batch_events(self, batch_id: str) -> list[dict]:
        with self.connect() as db:
            row = db.execute("SELECT record_json FROM private_settlement_batches WHERE chain_id=? AND contract=? AND batch_id=?",
                             (self.config.chain_id, self.config.settlement_contract.lower(), batch_id.lower())).fetchone()
            if not row:
                return []
            record = json.loads(row["record_json"])
            cancelled_nonces = {(x["intent"]["owner"].lower(), str(x["intent"]["nonce"])) for x in record.get("intents", [])}
            cancelled_nonces.update((x["owner"].lower(), str(x["nonce"])) for x in record.get("allocations", []))
            rows = db.execute("SELECT * FROM private_settlement_index_events WHERE chain_id=? AND contract=? AND canonical=1 ORDER BY block_number,log_index",
                              (self.config.chain_id, self.config.settlement_contract.lower())).fetchall()
        out = []
        for item in rows:
            args = json.loads(item["args_json"])
            if args.get("batchId", "").lower() == batch_id.lower() or (item["event_name"] in ("IntentNonceCancelled", "AllocationNonceCancelled") and (item["subject_owner"], item["subject_nonce"]) in cancelled_nonces):
                out.append({"source": "chain", "finality": "confirmed", "event": item["event_name"], "args": args,
                            "txHash": item["tx_hash"], "logIndex": item["log_index"], "blockNumber": item["block_number"], "blockHash": item["block_hash"]})
        return out

    def history(self, owner: str) -> dict:
        self.sync_indexer()
        with self.connect() as db:
            rows = db.execute("SELECT * FROM private_settlement_index_events WHERE chain_id=? AND contract=? AND canonical=1 AND ((event_name='FillSettled' AND (lower(json_extract(args_json,'$.buyer'))=? OR lower(json_extract(args_json,'$.seller'))=?)) OR (event_name IN ('IntentNonceCancelled','AllocationNonceCancelled') AND lower(subject_owner)=?)) ORDER BY block_number DESC,log_index DESC",
                              (self.config.chain_id, self.config.settlement_contract.lower(), owner.lower(), owner.lower(), owner.lower())).fetchall()
        return {"owner": owner, "chainId": self.config.chain_id, "contract": self.config.settlement_contract,
                "source": "indexed_chain_logs", "events": [{"event": row["event_name"], "args": json.loads(row["args_json"]),
                "txHash": row["tx_hash"], "logIndex": row["log_index"], "blockNumber": row["block_number"],
                "blockHash": row["block_hash"], "finality": "confirmed"} for row in rows]}

    def cleanup_expired_payloads(self, *, now: int | None = None) -> int:
        """Drop private/signature payload after expiry + configured retention; keep public hashes/history."""
        now = now or self.chain_timestamp()
        cutoff = now - self.config.raw_retention_seconds
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT chain_id,contract,batch_id,record_json,status,idempotency_key FROM private_settlement_batches WHERE permit_deadline<? AND status IN ('EXPIRED','CANCELLED','CONFIRMED','FAILED_ONCHAIN') AND updated_at<?",
                              (now, cutoff)).fetchall()
            count = 0
            for row in rows:
                record = json.loads(row["record_json"])
                record.pop("intents", None)
                record.pop("proofEvidence", None)
                record.pop("intentChecks", None)
                record.pop("serviceSignature", None)
                record.pop("allocations", None)
                record.pop("batchPermit", None)
                db.execute("UPDATE private_settlement_batches SET record_json=? WHERE chain_id=? AND contract=? AND batch_id=?",
                           (_canonical(record), row["chain_id"], row["contract"], row["batch_id"]))
                db.execute("DELETE FROM private_settlement_allocations WHERE chain_id=? AND contract=? AND batch_id=?",
                           (row["chain_id"], row["contract"], row["batch_id"]))
                if row["idempotency_key"]:
                    db.execute("UPDATE private_settlement_requests SET response_json=NULL WHERE idempotency_key=? AND state='SUCCEEDED'",
                               (row["idempotency_key"],))
                count += 1
            db.commit()
        return count
