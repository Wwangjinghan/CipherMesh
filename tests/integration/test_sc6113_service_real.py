"""Real-proof SC6113 backend chain. Run explicitly with pytest -m ezkl."""
from __future__ import annotations

import json
import math
import os
import socket
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from eth_account import Account
from eth_utils import keccak
from web3 import Web3

from src.privacy.ezkl_worker_client import EzklWorkerClient
from src.privacy.proof_provider import CIRCUIT_VERSION, MODEL_VERSION
from src.privacy.ezkl_worker_client import EzklWorkerError
from src.sc6113_api.app import create_app
from src.sc6113_api.config import SC6113Config
from src.sc6113_api.service import INTENT_FIELDS, ChainSnapshot, SC6113BatchService, _typed_message, compute_pair_id, derive_intent_id

pytestmark = pytest.mark.ezkl
ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "contracts"
ARTIFACTS = CONTRACTS / "artifacts"
MANIFEST = ROOT / ".runtime/zk-artifacts/ezkl-bb-v1/bollinger-band-v1/manifest.json"


def _port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _artifact(name):
    return json.loads((ARTIFACTS / f"{name}.json").read_text(encoding="utf-8"))


def _deploy(w3, artifact, args, sender):
    contract = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    tx = contract.constructor(*args).transact({"from": sender, "gas": 10_000_000})
    receipt = w3.eth.wait_for_transaction_receipt(tx, timeout=30)
    assert receipt.status == 1
    return w3.eth.contract(address=receipt.contractAddress, abi=artifact["abi"])


@pytest.fixture(scope="module")
def real_batch(tmp_path_factory):
    assert MANIFEST.is_file(), "Restore the Phase 2A EZKL artifact bundle before running this integration."
    port = _port()
    node = CONTRACTS / "node_modules/.bin/ganache.cmd" if os.name == "nt" else CONTRACTS / "node_modules/.bin/ganache"
    process = subprocess.Popen(
        [str(node), "--server.port", str(port), "--chain.chainId", "31337", "--wallet.seed", "sc6113-phase3a-local", "--logging.quiet"],
        cwd=CONTRACTS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    rpc = f"http://127.0.0.1:{port}"
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 10}))
    try:
        for _ in range(100):
            if w3.is_connected():
                break
            time.sleep(.1)
        assert w3.is_connected()
        accounts = w3.eth.accounts
        service_key = Account.create().key.hex()
        service_address = Account.from_key(service_key).address
        base_address, quote_address = accounts[8], accounts[9]
        settlement = _deploy(w3, _artifact("CipherMeshBatchSettlementV2"), (accounts[0], base_address, quote_address, service_address), accounts[0])
        chain_id = w3.eth.chain_id
        pair_id = settlement.functions.pairId().call().hex()
        cfg = SC6113Config(
            rpc_url=rpc, chain_id=chain_id, settlement_contract=settlement.address,
            base_token=base_address, quote_token=quote_address,
            artifact_root=ROOT / ".runtime/zk-artifacts", manifest_path=MANIFEST,
            database_path=tmp_path_factory.mktemp("sc6113-db") / "api.sqlite3",
            service_private_key=service_key, policy_hash="0x" + keccak(text="SC6113_SERVICE_BUNDLE_V1").hex(),
            intent_policy_hash="0x" + keccak(text="SC6113_INTENT_POLICY_V1").hex(),
            policy_version_hash="0x" + keccak(text="SC6113_SIGNAL_DIRECTION_V1").hex(),
            allow_unsafe_ezkl=os.getenv("SC6113_ALLOW_UNSAFE_EZKL") == "1", batch_ttl_seconds=600,
        )
        client = EzklWorkerClient(artifact_root=cfg.artifact_root, timeout_seconds=180)
        buys = [3100.0 + 5.0 * math.sin(i) for i in range(19)] + [2800.0]
        sells = [2900.0 + 5.0 * math.sin(i) for i in range(19)] + [3200.0]
        proofs = [client.prove(prices=prices, manifest_path=MANIFEST, model_version=MODEL_VERSION, circuit_version=CIRCUIT_VERSION).proof_hex for prices in (buys, buys, sells, sells)]
        assert all(proofs)
        now = w3.eth.get_block("latest")["timestamp"]
        wallets = [Account.create() for _ in range(3)]
        specs = [
            (0, 600_000_000, 660, 400_000_000_000, 450_000_000),
            (0, 400_000_000, 650, 270_000_000_000, 300_000_000),
            (1, 800_000_000, 640, 800_000_000, 500_000_000_000),
        ]
        intents = []
        for i, (wallet, spec) in enumerate(zip(wallets, specs, strict=True)):
            side, quantity, limit, max_pay, min_receive = spec
            nonce = i + 401
            row = {
                "intentId": derive_intent_id(wallet.address, "0x" + pair_id, nonce), "owner": wallet.address,
                "pairId": "0x" + pair_id, "baseToken": base_address, "quoteToken": quote_address,
                "side": side, "quantityBaseAtoms": quantity, "limitPriceQuoteAtomsPerBaseAtom": limit,
                "maxPayAtoms": max_pay, "minReceiveAtoms": min_receive, "nonce": nonce,
                "deadline": now + 1800, "policyHash": cfg.intent_policy_hash,
            }
            signature = Account.sign_message(_typed_message("IntentV2", row, chain_id, settlement.address), wallet.key).signature.hex()
            intents.append({"intent": row, "signature": "0x" + signature, "proofHex": proofs[i]})
        app = create_app(cfg)
        try:
            yield {"app": app, "cfg": cfg, "intents": intents, "proofs": proofs, "wallets": wallets, "w3": w3, "contract": settlement, "process": process}
        finally:
            process.terminate()
            process.wait(timeout=10)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def test_real_three_user_proofs_prepare_permit_and_exact_idempotent_retry(real_batch):
    client = real_batch["app"].test_client()
    payload = {"idempotencyKey": "real-three-users-0001", "intents": real_batch["intents"]}
    start = time.perf_counter()
    response = client.post("/api/sc6113/batches/prepare", json=payload)
    elapsed = time.perf_counter() - start
    assert response.status_code == 200, response.json
    result = response.json
    assert len(result["proofEvidence"]) == 3 and len(result["intentChecks"]) == 3
    assert len(result["fills"]) == 2 and result["batch"]["totalBaseAtoms"] == 800_000_000
    assert result["status"] == "AWAITING_USER_ALLOCATION_SIGNATURES"
    assert result["proofClaim"].endswith("not circuit constraints.")
    assert all(not allocation.get("signature") for allocation in result["allocations"])
    digest_abi = real_batch["contract"].functions.hashPermit((
        result["batchPermit"]["batchHash"], result["batchPermit"]["proofEvidenceRoot"],
        result["batchPermit"]["intentCheckRoot"], result["batchPermit"]["policyHash"],
        result["batchPermit"]["verifierEpoch"], result["batchPermit"]["permitNonce"],
        result["batchPermit"]["issuedAt"], result["batchPermit"]["deadline"],
    )).call()
    assert digest_abi.hex() == result["batchPermitDigest"].removeprefix("0x")
    recovered = Account.recover_message(
        _typed_message("BatchPermitV2", result["batchPermit"], real_batch["cfg"].chain_id, real_batch["cfg"].settlement_contract),
        signature=bytes.fromhex(result["serviceSignature"].removeprefix("0x")),
    )
    assert recovered.lower() == result["verifierSigner"].lower()
    assert client.post("/api/sc6113/batches/prepare", json=payload).json == result
    assert client.post("/api/sc6113/batches/prepare", json=payload).headers["Idempotency-Replayed"] == "true"
    print(f"SC6113 real proof batch: 3 proofs, 2 fills, 1 permit; elapsed={elapsed:.2f}s")


def test_valid_proof_cannot_be_rebound_to_opposite_signed_intent(real_batch):
    client = real_batch["app"].test_client()
    altered = json.loads(json.dumps(real_batch["intents"]))
    altered[0]["intent"]["side"] = 1
    # The wallet signature is still for BUY; validation must fail and no permit is returned.
    response = client.post("/api/sc6113/batches/prepare", json={"idempotencyKey": "rebind-test-0001", "intents": altered})
    assert response.status_code == 422
    assert response.json["errorCode"] == "INTENT_SIGNATURE_INVALID"
    assert "serviceSignature" not in response.json


def test_valid_proof_cannot_be_rebound_to_another_valid_intent(real_batch):
    altered = json.loads(json.dumps(real_batch["intents"]))
    row = altered[0]["intent"]
    row["quantityBaseAtoms"] = 550_000_000
    altered[0]["signature"] = "0x" + Account.sign_message(
        _typed_message("IntentV2", row, real_batch["cfg"].chain_id, real_batch["cfg"].settlement_contract),
        real_batch["wallets"][0].key,
    ).signature.hex()
    response = real_batch["app"].test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": "valid-proof-rebind-0001", "intents": altered,
    })
    assert response.status_code == 409
    assert response.json["errorCode"] == "PROOF_INTENT_REBINDING"
    assert "serviceSignature" not in response.json


def test_real_valid_sell_signal_mismatched_with_buyer_intent_is_rejected(real_batch):
    altered = json.loads(json.dumps(real_batch["intents"]))
    altered[0]["proofHex"] = real_batch["proofs"][3]
    response = real_batch["app"].test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": "signal-side-mismatch-001", "intents": altered,
    })
    assert response.status_code == 422
    assert response.json["errorCode"] == "SIGNAL_SIDE_MISMATCH"
    assert "serviceSignature" not in response.json


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("quantityBaseAtoms", 0, "INTENT_TERMS_INVALID"),
    ("limitPriceQuoteAtomsPerBaseAtom", 0, "INTENT_TERMS_INVALID"),
    ("deadline", 1, "INTENT_EXPIRED_OR_DEADLINE_INVALID"),
    ("baseToken", "0x4000000000000000000000000000000000000004", "TOKEN_NOT_ALLOWED"),
    ("policyHash", "0x" + "99" * 32, "INTENT_POLICY_NOT_ALLOWED"),
])
def test_signed_intent_policy_and_term_failures_do_not_issue_permits(real_batch, field, value, expected):
    altered = json.loads(json.dumps(real_batch["intents"]))
    altered[0]["intent"][field] = value
    altered[0]["signature"] = "0x" + Account.sign_message(
        _typed_message("IntentV2", altered[0]["intent"], real_batch["cfg"].chain_id,
                       real_batch["cfg"].settlement_contract),
        real_batch["wallets"][0].key,
    ).signature.hex()
    response = real_batch["app"].test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": f"bad-{field.lower()}-0001", "intents": altered,
    })
    assert response.status_code == 422
    assert response.json["errorCode"] == expected
    assert "serviceSignature" not in response.json


def test_chain_cancelled_nonce_is_rejected_before_permit(real_batch):
    wallet = real_batch["wallets"][0]
    w3, contract = real_batch["w3"], real_batch["contract"]
    nonce = 9001
    fund = w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": wallet.address, "value": 10**17})
    w3.eth.wait_for_transaction_receipt(fund)
    tx_count = w3.eth.get_transaction_count(wallet.address)
    cancel_tx = contract.functions.cancelIntentNonce(nonce).build_transaction({
        "from": wallet.address, "nonce": tx_count, "chainId": w3.eth.chain_id,
        "gas": 150_000, "gasPrice": w3.eth.gas_price,
    })
    signed_cancel = Account.sign_transaction(cancel_tx, wallet.key)
    cancel_hash = w3.eth.send_raw_transaction(signed_cancel.raw_transaction)
    assert w3.eth.wait_for_transaction_receipt(cancel_hash).status == 1

    altered = json.loads(json.dumps(real_batch["intents"]))
    row = altered[0]["intent"]
    row["nonce"] = nonce
    row["intentId"] = derive_intent_id(wallet.address, row["pairId"], nonce)
    altered[0]["signature"] = "0x" + Account.sign_message(
        _typed_message("IntentV2", row, real_batch["cfg"].chain_id, real_batch["cfg"].settlement_contract),
        wallet.key,
    ).signature.hex()
    response = real_batch["app"].test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": "cancelled-intent-nonce-0001", "intents": altered,
    })
    assert response.status_code == 409
    assert response.json["errorCode"] == "INTENT_NONCE_ALREADY_USED"
    assert "serviceSignature" not in response.json


def test_modified_proof_body_is_rejected_by_real_worker(real_batch):
    altered = json.loads(json.dumps(real_batch["intents"]))
    proof = bytearray.fromhex(altered[0]["proofHex"])
    proof[-1] ^= 1
    altered[0]["proofHex"] = proof.hex()
    response = real_batch["app"].test_client().post("/api/sc6113/batches/prepare", json={"idempotencyKey": "tamper-proof-0001", "intents": altered})
    assert response.status_code == 422
    assert "serviceSignature" not in response.json


def test_unparseable_public_instance_is_rejected_without_permit(real_batch):
    altered = json.loads(json.dumps(real_batch["intents"]))
    altered[0]["proofHex"] = "00"
    response = real_batch["app"].test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": "bad-public-instances-0001", "intents": altered,
    })
    assert response.status_code == 422
    assert response.json["errorCode"] == "PUBLIC_INSTANCE_DECODE_FAILED"
    assert "serviceSignature" not in response.json


def test_unsafe_artifact_requires_explicit_course_prototype_opt_in(real_batch, tmp_path):
    cfg = replace(real_batch["cfg"], allow_unsafe_ezkl=False, database_path=tmp_path / "unsafe.sqlite3")
    response = create_app(cfg).test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": "unsafe-mode-disabled-0001", "intents": real_batch["intents"],
    })
    assert response.status_code == 503
    assert response.json["errorCode"] == "UNSAFE_EZKL_DISABLED"
    assert "serviceSignature" not in response.json


@pytest.mark.parametrize("error_code", ["EZKL_WORKER_TIMEOUT", "EZKL_WORKER_CRASH"])
def test_worker_timeout_or_crash_never_signs_a_permit(real_batch, tmp_path, error_code):
    cfg = replace(real_batch["cfg"], database_path=tmp_path / f"{error_code}.sqlite3")
    pair = compute_pair_id(cfg.chain_id, cfg.base_token, cfg.quote_token)
    contract = SimpleNamespace(functions=SimpleNamespace())
    snapshot = ChainSnapshot(cfg.chain_id, real_batch["w3"].eth.get_block("latest")["timestamp"], pair, 1,
                             Account.from_key(cfg.service_private_key).address, contract)

    class Reader:
        def connect(self):
            return snapshot

    def crash_worker():
        raise EzklWorkerError(error_code, "redacted worker failure")

    service = SC6113BatchService(cfg, chain_reader=Reader(), worker_factory=crash_worker)
    response = create_app(cfg, service).test_client().post("/api/sc6113/batches/prepare", json={
        "idempotencyKey": f"{error_code.lower()}-0001", "intents": real_batch["intents"],
    })
    assert response.status_code == 422
    assert response.json["errorCode"] == error_code
    assert response.json["stage"] == "proof_verify"
    assert "serviceSignature" not in response.json
