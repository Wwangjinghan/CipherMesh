from __future__ import annotations

import json

import pytest
from eth_account import Account
from eth_utils import keccak

from src.private_settlement_api.app import create_app
from src.private_settlement_api.config import PrivateSettlementConfig
from src.private_settlement_api.service import IdempotencyStore, PrivateSettlementError, decode_public_instances


def _config(tmp_path):
    return PrivateSettlementConfig(
        rpc_url="http://127.0.0.1:8545", chain_id=31337,
        settlement_contract="0x1000000000000000000000000000000000000001",
        base_token="0x2000000000000000000000000000000000000002",
        quote_token="0x3000000000000000000000000000000000000003",
        artifact_root=tmp_path, manifest_path=tmp_path / "manifest.json",
        database_path=tmp_path / "idempotency.sqlite3", service_private_key=Account.create().key.hex(),
        policy_hash="0x" + keccak(text="bundle").hex(),
        intent_policy_hash="0x" + keccak(text="intent").hex(),
        policy_version_hash="0x" + keccak(text="version").hex(), allow_unsafe_ezkl=True,
    )


def test_flask_rejects_fixture_shaped_or_client_selected_trust_inputs(tmp_path):
    app = create_app(_config(tmp_path))
    client = app.test_client()
    response = client.post("/api/private-settlements/batches/prepare", json={
        "idempotencyKey": "test-key-0001", "chainId": 1, "policyHash": "0x00",
        "artifactManifest": "client-choice", "intents": [],
    })
    assert response.status_code == 400
    assert response.json == {"errorCode": "REQUEST_SCHEMA_INVALID", "stage": "request", "retryable": False}
    assert "serviceSignature" not in response.json


def test_public_instance_decode_rejects_fixture_boolean_and_bad_layout(tmp_path):
    manifest_dir = tmp_path / "bundle"
    manifest_dir.mkdir()
    (manifest_dir / "settings.json").write_text(json.dumps({"model_output_scales": [13] * 5}))
    (manifest_dir / "manifest.json").write_text("{}")
    with pytest.raises(PrivateSettlementError, match="PUBLIC_INSTANCE_DECODE_FAILED"):
        decode_public_instances(b'{"verified":true,"signal":1}', manifest_dir / "manifest.json")


def test_idempotency_store_prevents_proof_rebinding_and_conflicting_reservation(tmp_path):
    store = IdempotencyStore(tmp_path / "idempotency.sqlite3")
    assert store.claim("first-key", "request-digest", 100) == ("OWNER", None)
    evidence = [{"proofDigest": "0x" + "11" * 32}]
    intent = {"intentId": "0x" + "22" * 32, "_digest": "0x" + "33" * 32,
              "owner": "0x0000000000000000000000000000000000000001", "nonce": 4, "_batch_id": "0x" + "44" * 32}
    store.check_bindings(evidence, [intent], 100)
    store.complete("first-key", "request-digest", {"status": "ok"}, evidence, [intent], 500, 100)
    other = dict(intent, intentId="0x" + "55" * 32, _digest="0x" + "66" * 32, _batch_id="0x" + "77" * 32)
    with pytest.raises(PrivateSettlementError, match="PROOF_INTENT_REBINDING"):
        store.check_bindings(evidence, [other], 101)


def test_request_claim_replays_only_identical_payload(tmp_path):
    store = IdempotencyStore(tmp_path / "idempotency.sqlite3")
    assert store.claim("same-key-123", "d1", 10) == ("OWNER", None)
    with pytest.raises(PrivateSettlementError, match="IDEMPOTENCY_KEY_REUSED"):
        store.claim("same-key-123", "d2", 11)


def test_manifest_identity_mismatch_returns_no_permit_before_worker(tmp_path):
    app = create_app(_config(tmp_path))
    intent_fields = {
        "intentId": "0x" + "11" * 32, "owner": "0x0000000000000000000000000000000000000001",
        "pairId": "0x" + "22" * 32, "baseToken": "0x2000000000000000000000000000000000000002",
        "quoteToken": "0x3000000000000000000000000000000000000003", "side": 0,
        "quantityBaseAtoms": 1, "limitPriceQuoteAtomsPerBaseAtom": 1,
        "maxPayAtoms": 1, "minReceiveAtoms": 1, "nonce": 1, "deadline": 2,
        "policyHash": "0x" + "33" * 32,
    }
    payload = {"idempotencyKey": "bad-manifest-0001", "intents": [
        {"intent": dict(intent_fields, intentId="0x" + f"{i + 1:02x}" * 32), "signature": "0x00", "proofHex": "00"}
        for i in range(3)
    ]}
    response = app.test_client().post("/api/private-settlements/batches/prepare", json=payload)
    assert response.status_code == 503
    assert response.json["errorCode"] == "EZKL_ARTIFACT_MISMATCH"
    assert "serviceSignature" not in response.json
