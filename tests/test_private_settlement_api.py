from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

import pytest
from eth_account import Account
from eth_utils import keccak

from src.private_settlement_api.app import create_app
from src.private_settlement_api.config import PrivateSettlementConfig
from src.private_settlement_api.service import (
    ChainSnapshot, IdempotencyStore, PrivateSettlementError, PrivateSettlementService,
    compute_pair_id, decode_public_instances,
)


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


def test_intent_deadline_uses_chain_time_and_rejects_client_override(tmp_path):
    cfg = replace(_config(tmp_path), intent_ttl_seconds=7200)
    chain_timestamp = int(time.time()) - 1800
    pair_id = compute_pair_id(cfg.chain_id, cfg.base_token, cfg.quote_token)

    class Reader:
        def connect(self):
            return ChainSnapshot(cfg.chain_id, chain_timestamp, pair_id, 1, Account.create().address, None)

    service = PrivateSettlementService(cfg, chain_reader=Reader())
    client = create_app(service=service).test_client()
    payload = {
        "owner": Account.create().address, "side": "BUY",
        "quantityBaseAtoms": "600000000", "limitPriceQuoteAtomsPerBaseAtom": "660",
        "maxPayAtoms": "396000000000", "minReceiveAtoms": "450000000",
        "nonce": "12345",
    }
    response = client.post("/api/private-settlements/intents/typed-data", json=payload)
    assert response.status_code == 200
    assert int(response.json["intent"]["deadline"]) == chain_timestamp + 7200
    assert int(response.json["typedData"]["message"]["deadline"]) == chain_timestamp + 7200

    response = client.post("/api/private-settlements/intents/typed-data", json={**payload, "deadline": str(chain_timestamp + 99999)})
    assert response.status_code == 400
    assert response.json["errorCode"] == "REQUEST_SCHEMA_INVALID"


def test_two_hour_ttl_requires_explicit_local_configuration(tmp_path):
    defaults = _config(tmp_path)
    assert defaults.intent_ttl_seconds == 1800
    assert defaults.batch_ttl_seconds == 600
    assert defaults.permit_grace_seconds == 300
    local = replace(defaults, intent_ttl_seconds=7200, batch_ttl_seconds=7200)
    assert (local.intent_ttl_seconds, local.batch_ttl_seconds, local.permit_grace_seconds) == (7200, 7200, 300)
    with pytest.raises(ValueError, match="PRIVATE_SETTLEMENT_INTENT_TTL_INVALID"):
        replace(defaults, intent_ttl_seconds=7201)
    with pytest.raises(ValueError, match="PRIVATE_SETTLEMENT_BATCH_TTL_INVALID"):
        replace(defaults, batch_ttl_seconds=7201)


def test_local_deployment_explicitly_generates_two_hour_acceptance_ttls():
    source = (Path(__file__).parents[1] / "contracts" / "scripts" / "deploy-private-settlement-local.mjs").read_text(encoding="utf-8")
    assert 'ps("PRIVATE_SETTLEMENT_INTENT_TTL_SECONDS", "7200")' in source
    assert 'ps("PRIVATE_SETTLEMENT_BATCH_TTL_SECONDS", "7200")' in source
    assert 'ps("PRIVATE_SETTLEMENT_PERMIT_GRACE_SECONDS", "300")' in source
