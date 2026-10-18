from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
import time

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak

from src.private_settlement_api.config import PrivateSettlementConfig
from src.private_settlement_api.lifecycle import BatchLifecycle, DECLINE_TYPES, expiry_error_code
from src.private_settlement_api.service import IdempotencyStore, PrivateSettlementError
from src.private_settlement.eip712 import DOMAIN_NAME, DOMAIN_VERSION


def _config(tmp_path):
    return PrivateSettlementConfig(
        rpc_url="http://127.0.0.1:8545", chain_id=31337,
        settlement_contract="0x1000000000000000000000000000000000000001",
        base_token="0x2000000000000000000000000000000000000002",
        quote_token="0x3000000000000000000000000000000000000003",
        artifact_root=tmp_path, manifest_path=tmp_path / "manifest.json",
        database_path=tmp_path / "lifecycle.sqlite3", service_private_key=Account.create().key.hex(),
        policy_hash="0x" + keccak(text="bundle").hex(),
        intent_policy_hash="0x" + keccak(text="intent").hex(),
        policy_version_hash="0x" + keccak(text="version").hex(), allow_unsafe_ezkl=True,
        raw_retention_seconds=60,
    )


def _insert_batch(lifecycle, owner, batch_id, batch_hash, deadline, *, status="AWAITING_USER_SIGNATURES", updated=1, permit_deadline=None):
    now = 100
    record = {"batch": {"deadline": deadline}, "batchHash": batch_hash,
              "allocations": [{"owner": owner, "nonce": 92}],
              "intents": [{"intent": {"owner": owner, "nonce": 91, "intentId": "0x" + "44" * 32}}]}
    with lifecycle.connect() as db:
        db.execute("INSERT INTO private_settlement_batches(chain_id,contract,batch_id,batch_hash,status,deadline,permit_deadline,record_json,created_at,updated_at,idempotency_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (lifecycle.config.chain_id, lifecycle.config.settlement_contract.lower(), batch_id, batch_hash,
                    status, deadline, permit_deadline or deadline, json.dumps(record), updated, updated, "idem-" + batch_id))
        db.execute("INSERT INTO private_settlement_allocations(chain_id,contract,batch_id,owner,intent_id,intent_nonce,allocation_nonce,allocation_json) VALUES(?,?,?,?,?,?,?,?)",
                   (lifecycle.config.chain_id, lifecycle.config.settlement_contract.lower(), batch_id, owner.lower(),
                    "0x" + "44" * 32, "91", "92", "{}"))
    return record


def test_signed_decline_is_offchain_batch_cancellation_only(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    lc = BatchLifecycle(cfg)
    wallet = Account.create()
    owner = wallet.address
    batch_id, batch_hash, deadline = "0x" + "33" * 32, "0x" + "55" * 32, 500
    _insert_batch(lc, owner, batch_id, batch_hash, deadline)
    typed = {
        "types": {"EIP712Domain": [
            {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
            {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"}],
            "BatchDeclineV2": DECLINE_TYPES},
        "primaryType": "BatchDeclineV2",
        "domain": {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": cfg.chain_id,
                   "verifyingContract": cfg.settlement_contract},
        "message": {"batchHash": batch_hash, "owner": owner, "deadline": deadline},
    }
    signature = Account.sign_message(encode_typed_data(full_message=typed), wallet.key).signature.hex()
    monkeypatch.setattr(lc, "chain_timestamp", lambda: 200)
    monkeypatch.setattr(lc, "status", lambda bid: {"status": lc._get(bid)["status"]})
    assert lc.decline(batch_id, owner, deadline, "0x" + signature)["status"] == "CANCELLED"
    assert lc._get(batch_id)["status"] == "CANCELLED"


def test_expired_decline_and_payload_retention_are_explicit(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    lc = BatchLifecycle(cfg)
    wallet = Account.create()
    owner = wallet.address
    batch_id, batch_hash, deadline = "0x" + "33" * 32, "0x" + "55" * 32, 150
    _insert_batch(lc, owner, batch_id, batch_hash, deadline)
    typed = {
        "types": {"EIP712Domain": [
            {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
            {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"}],
            "BatchDeclineV2": DECLINE_TYPES},
        "primaryType": "BatchDeclineV2",
        "domain": {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": cfg.chain_id,
                   "verifyingContract": cfg.settlement_contract},
        "message": {"batchHash": batch_hash, "owner": owner, "deadline": deadline},
    }
    signature = Account.sign_message(encode_typed_data(full_message=typed), wallet.key).signature.hex()
    monkeypatch.setattr(lc, "chain_timestamp", lambda: 200)
    with pytest.raises(PrivateSettlementError, match="BATCH_EXPIRED"):
        lc.decline(batch_id, owner, deadline, "0x" + signature)
    assert lc._get(batch_id)["status"] == "EXPIRED"

    key = "retained-idem-key"
    store = IdempotencyStore(cfg.database_path)
    with lc.connect() as db:
        db.execute("INSERT INTO private_settlement_requests VALUES(?,?,?,?,?)", (key, "digest", "SUCCEEDED", 1, '{"private":"response"}'))
        db.execute("UPDATE private_settlement_batches SET status='CONFIRMED',permit_deadline=2,updated_at=1,idempotency_key=? WHERE batch_id=?", (key, batch_id))
    assert lc.cleanup_expired_payloads(now=10_000) == 1
    with lc.connect() as db:
        assert db.execute("SELECT response_json FROM private_settlement_requests WHERE idempotency_key=?", (key,)).fetchone()[0] is None
    with pytest.raises(PrivateSettlementError, match="IDEMPOTENCY_RESULT_EXPIRED"):
        store.claim(key, "digest", 10_000)


def test_indexed_chain_nonce_cancel_marks_matching_open_proposal_cancelled(tmp_path):
    lc = BatchLifecycle(_config(tmp_path))
    wallet = Account.create()
    batch_id, batch_hash = "0x" + "33" * 32, "0x" + "55" * 32
    _insert_batch(lc, wallet.address, batch_id, batch_hash, 500)
    with lc.connect() as db:
        lc._apply_nonce_cancellation(db, "IntentNonceCancelled", wallet.address, "91")
    assert lc._get(batch_id)["status"] == "CANCELLED"
    assert lc._get(batch_id)["error_code"] == "CHAIN_INTENTNONCECANCELLED"


def test_submit_rejects_expired_permit_before_operator_broadcast(tmp_path, monkeypatch):
    service_wallet, operator = Account.create(), Account.create()
    cfg = replace(_config(tmp_path), operator_private_key=operator.key.hex(), operator_submission_enabled=True)
    lc = BatchLifecycle(cfg)
    batch_id, batch_hash = "0x" + "33" * 32, "0x" + "55" * 32
    deadline = int(time.time()) + 300
    _insert_batch(lc, service_wallet.address, batch_id, batch_hash, deadline, status="READY_TO_SUBMIT")
    with lc.connect() as db:
        record = json.loads(db.execute("SELECT record_json FROM private_settlement_batches WHERE batch_id=?", (batch_id,)).fetchone()[0])
        record["batchPermit"] = {"deadline": int(time.time()) - 1}
        db.execute("UPDATE private_settlement_batches SET record_json=? WHERE batch_id=?", (json.dumps(record), batch_id))
    fake_w3 = SimpleNamespace(eth=SimpleNamespace(get_block=lambda _tag: {"timestamp": int(time.time())}))
    monkeypatch.setattr(lc, "refresh", lambda _row: None)
    fake_contract = SimpleNamespace(functions=SimpleNamespace(
        batchStatus=lambda _batch_id: SimpleNamespace(call=lambda: 0)
    ))
    monkeypatch.setattr(lc, "contract", lambda: (fake_w3, fake_contract))
    with pytest.raises(PrivateSettlementError, match="BATCH_PERMIT_EXPIRED"):
        lc.submit(batch_id)
    assert lc._get(batch_id)["status"] == "EXPIRED"
    assert lc._get(batch_id)["tx_hash"] is None


def test_batch_and_permit_expiry_are_distinguishable():
    assert expiry_error_code(201, 200, 500) == "BATCH_EXPIRED"
    assert expiry_error_code(201, 500, 200) == "BATCH_PERMIT_EXPIRED"
    assert expiry_error_code(199, 200, 200) is None
