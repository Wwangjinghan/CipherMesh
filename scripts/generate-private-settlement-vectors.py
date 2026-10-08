"""Generate the deterministic private settlement V2 cross-language vector.

The four fixed test keys are supplied through explicit environment variables.
They are never written to the vector or repository. This command refuses to
run unless PRIVATE_SETTLEMENT_VECTOR_TEST_MODE=1 is set.
"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak
from web3 import Web3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.private_settlement.commitments import (
    fill_leaf,
    fills_root,
    intent_check_leaf,
    intent_root,
    ordered_record_root,
    proof_evidence_leaf,
)
from src.private_settlement.eip712 import DOMAIN, DOMAIN_NAME, DOMAIN_VERSION, TYPES, digest
from src.private_settlement_api.service import compute_pair_id, derive_intent_id


OUTPUT = ROOT / "protocol" / "private-settlement" / "test-vectors-v2.json"
BASE_TOKEN = "0x2000000000000000000000000000000000000002"
QUOTE_TOKEN = "0x3000000000000000000000000000000000000003"
CONTRACT = "0x1000000000000000000000000000000000000001"
CHAIN_ID = 31337
INTENT_POLICY = "0x" + keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_INTENT_POLICY_V1").hex()
POLICY_VERSION = "0x" + keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_SIGNAL_DIRECTION_V1").hex()
SERVICE_POLICY = "0x" + keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_SERVICE_BUNDLE_V1").hex()
MATCHER_VERSION = "0x" + keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_INTEGER_UNIFORM_V1").hex()
BATCH_ID = "0x" + keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_FIXED_VECTOR_BATCH_V2").hex()
ALLOCATION_NONCE_LABEL = keccak(text="CIPHERMESH_PRIVATE_SETTLEMENT_ALLOCATION_NONCE_V2")


def _hex(value: bytes) -> str:
    return "0x" + value.hex()


def _key(name: str) -> str:
    value = os.getenv(name, "")
    if not value.startswith("0x") or len(value) != 66:
        raise SystemExit(f"{name} must contain one explicit test-only 32-byte key")
    return value


def _typed(primary_type: str, message: dict, domain: dict):
    return encode_typed_data(full_message={
        "types": {"EIP712Domain": DOMAIN, primary_type: TYPES[primary_type]},
        "primaryType": primary_type,
        "domain": domain,
        "message": message,
    })


def _sign(primary_type: str, message: dict, domain: dict, key: str) -> str:
    return "0x" + Account.sign_message(_typed(primary_type, message, domain), key).signature.hex()


def _allocation_nonce(batch_hash: str, owner: str) -> int:
    return int.from_bytes(keccak(encode(
        ["bytes32", "address", "bytes32"],
        [bytes.fromhex(batch_hash[2:]), Web3.to_checksum_address(owner), ALLOCATION_NONCE_LABEL],
    )), "big")


def _mutation(name: str, primary_type: str, domain: dict, message: dict) -> dict:
    return {
        "name": name,
        "primaryType": primary_type,
        "domain": domain,
        "message": message,
        "digest": digest(
            primary_type,
            message,
            chain_id=domain["chainId"],
            verifying_contract=domain["verifyingContract"],
        ),
    }


def main() -> None:
    if os.getenv("PRIVATE_SETTLEMENT_VECTOR_TEST_MODE") != "1":
        raise SystemExit("PRIVATE_SETTLEMENT_VECTOR_TEST_MODE=1 is required")
    keys = {role: _key(f"PRIVATE_SETTLEMENT_VECTOR_{role.upper()}_KEY") for role in ("alice", "ben", "carol", "service")}
    signers = {role: Account.from_key(key).address for role, key in keys.items()}
    domain = {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": CHAIN_ID, "verifyingContract": CONTRACT}
    pair_id = compute_pair_id(CHAIN_ID, BASE_TOKEN, QUOTE_TOKEN)

    intent_specs = [
        ("alice", 0, 600_000_000, 660, 396_000_000_000, 450_000_000, 7),
        ("ben", 0, 400_000_000, 650, 260_000_000_000, 300_000_000, 9),
        ("carol", 1, 800_000_000, 640, 800_000_000, 512_000_000_000, 5),
    ]
    intents = []
    for role, side, quantity, limit, maximum, minimum, nonce in intent_specs:
        owner = signers[role]
        intents.append({
            "intentId": derive_intent_id(owner, pair_id, nonce),
            "owner": owner,
            "pairId": pair_id,
            "baseToken": Web3.to_checksum_address(BASE_TOKEN),
            "quoteToken": Web3.to_checksum_address(QUOTE_TOKEN),
            "side": side,
            "quantityBaseAtoms": quantity,
            "limitPriceQuoteAtomsPerBaseAtom": limit,
            "maxPayAtoms": maximum,
            "minReceiveAtoms": minimum,
            "nonce": nonce,
            "deadline": 2_000_000_900,
            "policyHash": INTENT_POLICY,
            "role": role,
        })
    intent_digests = {
        row["intentId"]: digest(
            "IntentV2", {key: value for key, value in row.items() if key != "role"},
            chain_id=CHAIN_ID, verifying_contract=CONTRACT,
        )
        for row in intents
    }

    static_evidence = [
        ("alice", "26ee9c34335f3db0b15ad360d7cac192cd7243e64555e6951e65505e4d40b851", "965699f1656a580757363568c40c8ba6723e7e1782314b316a6331664fc13f84", 1),
        ("ben", "6cebd9d668c67e3b30f207381e200c4e782539ef7ab784938d0caa0fa0ea76bd", "3f225ad3908e54c88625ba9573600fe88a9bd281bd8acc0507b30c2f7d53e87f", 1),
        ("carol", "5c8f87f61d1fdc9888f3c819f0dd3ec9d21eb15df6d6692b6ccb8e8cfa995954", "add355a8f9316a9f8d190ab431a0c3742d9b603541c1f31b97ae51cdd1a8d351", 2),
    ]
    by_role = {row["role"]: row for row in intents}
    evidence = []
    for role, proof_digest, public_digest, signal in static_evidence:
        row = {
            "intentId": by_role[role]["intentId"],
            "proofDigest": "0x" + proof_digest,
            "manifestDigest": "0x0034ab1c2d417442730b98442e3347e3d38a893058160c19e03f9c56d489f774",
            "circuitVersionHash": "0x8f90c318cd4401ff41d6302fd27430b0b33542fc85b26c6bcfa7b9f4b4330778",
            "modelVersionHash": "0xfb496a062aae33539806d7f4b09be17ee4029ef70c5a30c92819e72706bdc751",
            "publicInstancesDigest": "0x" + public_digest,
            "signal": signal,
            "verifierBuildHash": "0x708b4a238608d1ce307042c95d99c523368ae73706ad52199ce8c7e6d4f23092",
            "verificationRecordDigest": _hex(keccak(text=f"private-settlement-vector-verification:{role}")),
            "verifiedAt": 2_000_000_000,
            "expiresAt": 2_000_001_100,
        }
        row["digest"] = _hex(proof_evidence_leaf(row))
        evidence.append(row)
    evidence_by_id = {row["intentId"]: row for row in evidence}

    checks = []
    for intent in intents:
        row = {
            "intentId": intent["intentId"],
            "intentDigest": intent_digests[intent["intentId"]],
            "proofEvidenceDigest": evidence_by_id[intent["intentId"]]["digest"],
            "recoveredSigner": intent["owner"],
            "signal": 1 if intent["side"] == 0 else 2,
            "side": intent["side"],
            "quantityBaseAtoms": intent["quantityBaseAtoms"],
            "limitPriceQuoteAtomsPerBaseAtom": intent["limitPriceQuoteAtomsPerBaseAtom"],
            "nonce": intent["nonce"],
            "intentDeadline": intent["deadline"],
            "policyHash": intent["policyHash"],
            "policyVersionHash": POLICY_VERSION,
            "outcome": 1,
        }
        row["digest"] = _hex(intent_check_leaf(row))
        checks.append(row)

    fills = [
        {"fillIndex": 0, "buyIntentId": by_role["alice"]["intentId"], "sellIntentId": by_role["carol"]["intentId"], "quantityBaseAtoms": 480_000_000, "priceQuoteAtomsPerBaseAtom": 645, "quoteAmountAtoms": 309_600_000_000},
        {"fillIndex": 1, "buyIntentId": by_role["ben"]["intentId"], "sellIntentId": by_role["carol"]["intentId"], "quantityBaseAtoms": 320_000_000, "priceQuoteAtomsPerBaseAtom": 645, "quoteAmountAtoms": 206_400_000_000},
    ]
    fill_leaves = [_hex(fill_leaf(BATCH_ID, row["fillIndex"], row["buyIntentId"], row["sellIntentId"], row["quantityBaseAtoms"], row["priceQuoteAtomsPerBaseAtom"], row["quoteAmountAtoms"])) for row in fills]
    proof_root = _hex(ordered_record_root(evidence, proof_evidence_leaf))
    check_root = _hex(ordered_record_root(checks, intent_check_leaf))
    batch = {
        "batchId": BATCH_ID, "pairId": pair_id,
        "baseToken": Web3.to_checksum_address(BASE_TOKEN), "quoteToken": Web3.to_checksum_address(QUOTE_TOKEN),
        "clearingPriceQuoteAtomsPerBaseAtom": 645, "totalBaseAtoms": 800_000_000,
        "fillsHash": _hex(fills_root([bytes.fromhex(value[2:]) for value in fill_leaves])),
        "intentRoot": _hex(intent_root(intent_digests)), "proofEvidenceRoot": proof_root,
        "intentCheckRoot": check_root, "deadline": 2_000_000_800, "matcherVersion": MATCHER_VERSION,
    }
    batch_hash = digest("BatchV2", batch, chain_id=CHAIN_ID, verifying_contract=CONTRACT)
    alice_leaf = bytes.fromhex(fill_leaves[0][2:])
    allocation = {
        "batchHash": batch_hash, "owner": signers["alice"], "allocationDigest": _hex(fills_root([alice_leaf])),
        "side": 0, "baseDebitAtoms": 0, "baseCreditAtoms": 480_000_000,
        "quoteDebitAtoms": 309_600_000_000, "quoteCreditAtoms": 0,
        "maxPayAtoms": 396_000_000_000, "minReceiveAtoms": 450_000_000,
        "nonce": str(_allocation_nonce(batch_hash, signers["alice"])), "deadline": 2_000_001_100,
    }
    permit = {
        "batchHash": batch_hash, "proofEvidenceRoot": proof_root, "intentCheckRoot": check_root,
        "policyHash": SERVICE_POLICY, "verifierEpoch": 1, "permitNonce": str(int(BATCH_ID, 16)),
        "issuedAt": 2_000_000_000, "deadline": 2_000_001_100,
    }
    objects = {"IntentV2": {key: value for key, value in intents[0].items() if key != "role"}, "BatchV2": batch,
               "UserAllocationApprovalV2": allocation, "BatchPermitV2": permit}
    digests = {name: digest(name, value, chain_id=CHAIN_ID, verifying_contract=CONTRACT) for name, value in objects.items()}
    signatures = {
        "intents": {row["intentId"]: _sign("IntentV2", {key: value for key, value in row.items() if key != "role"}, domain, keys[row["role"]]) for row in intents},
        "UserAllocationApprovalV2": _sign("UserAllocationApprovalV2", allocation, domain, keys["alice"]),
        "BatchPermitV2": _sign("BatchPermitV2", permit, domain, keys["service"]),
    }

    mutations = []
    changed_domain = {**domain, "chainId": CHAIN_ID + 1}
    mutations.append(_mutation("chainId", "BatchV2", changed_domain, copy.deepcopy(batch)))
    changed_domain = {**domain, "verifyingContract": "0x4000000000000000000000000000000000000004"}
    mutations.append(_mutation("verifyingContract", "BatchV2", changed_domain, copy.deepcopy(batch)))
    for name, field, value in (
        ("baseToken", "baseToken", "0x5000000000000000000000000000000000000005"),
        ("totalBaseAtoms", "totalBaseAtoms", batch["totalBaseAtoms"] + 1),
        ("batchId", "batchId", "0x" + "66" * 32),
        ("proofEvidenceRoot", "proofEvidenceRoot", "0x" + "77" * 32),
        ("intentCheckRoot", "intentCheckRoot", "0x" + "88" * 32),
        ("deadline", "deadline", batch["deadline"] - 1),
    ):
        changed = copy.deepcopy(batch); changed[field] = value
        mutations.append(_mutation(name, "BatchV2", copy.deepcopy(domain), changed))
    changed = copy.deepcopy(allocation); changed["minReceiveAtoms"] += 1
    mutations.append(_mutation("minReceiveAtoms", "UserAllocationApprovalV2", copy.deepcopy(domain), changed))
    changed = copy.deepcopy(allocation); changed["nonce"] = str(int(changed["nonce"]) + 1)
    mutations.append(_mutation("allocationNonce", "UserAllocationApprovalV2", copy.deepcopy(domain), changed))
    changed = copy.deepcopy(allocation); changed["batchHash"] = "0x" + "99" * 32
    mutations.append(_mutation("sameOwnerRepeatedNonceDifferentBatch", "UserAllocationApprovalV2", copy.deepcopy(domain), changed))
    changed_fill = copy.deepcopy(fills[0]); changed_fill["quantityBaseAtoms"] += 1
    changed_leaf = fill_leaf(BATCH_ID, changed_fill["fillIndex"], changed_fill["buyIntentId"], changed_fill["sellIntentId"], changed_fill["quantityBaseAtoms"], changed_fill["priceQuoteAtomsPerBaseAtom"], changed_fill["quoteAmountAtoms"])
    changed_batch = copy.deepcopy(batch); changed_batch["fillsHash"] = _hex(fills_root([changed_leaf, bytes.fromhex(fill_leaves[1][2:])]))
    mutations.append(_mutation("fillQuantity", "BatchV2", copy.deepcopy(domain), changed_batch))

    vector = {
        "description": "Synthetic digest/signature vector for deterministic three-wallet matcher output. Proof metadata are test data, not real EZKL evidence. Signatures are test-only; no signing keys are stored.",
        "domain": domain, "testOnlySigners": signers, "pairId": pair_id,
        "intents": intents, "intent": objects["IntentV2"], "intentDigests": intent_digests,
        "intentRoot": batch["intentRoot"], "proofEvidence": evidence, "proofEvidenceRoot": proof_root,
        "intentChecks": checks, "intentCheckRoot": check_root, "fills": fills,
        "fillLeaves": fill_leaves, "fillsRoot": batch["fillsHash"], "batch": batch,
        "allocation": allocation, "permit": permit, "digests": digests,
        "signatures": signatures, "mutationVectors": mutations,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(vector, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(ROOT)} with domain {DOMAIN_NAME} v{DOMAIN_VERSION}")


if __name__ == "__main__":
    main()
