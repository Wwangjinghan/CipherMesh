import json
from pathlib import Path

from eth_account import Account
from eth_account.messages import encode_typed_data

from src.private_settlement.eip712 import DOMAIN, DOMAIN_NAME, DOMAIN_VERSION, TYPES, digest
from src.private_settlement.commitments import fill_leaf, fills_root, intent_check_leaf, intent_root, ordered_record_root, proof_evidence_leaf

VECTOR = json.loads((Path(__file__).parents[1] / "protocol/private-settlement/test-vectors-v2.json").read_text(encoding="utf-8"))


def test_python_eip712_vectors_and_signatures_are_stable():
    domain = VECTOR["domain"]
    objects = {
        "IntentV2": VECTOR["intent"],
        "BatchV2": VECTOR["batch"],
        "UserAllocationApprovalV2": VECTOR["allocation"],
        "BatchPermitV2": VECTOR["permit"],
    }
    for primary_type, message in objects.items():
        assert digest(primary_type, message, chain_id=domain["chainId"], verifying_contract=domain["verifyingContract"]) == VECTOR["digests"][primary_type]
    for intent in VECTOR["intents"]:
        signed_fields = {key: value for key, value in intent.items() if key != "role"}
        assert digest("IntentV2", signed_fields, chain_id=domain["chainId"], verifying_contract=domain["verifyingContract"]) == VECTOR["intentDigests"][intent["intentId"]]

    signers = {"UserAllocationApprovalV2": VECTOR["testOnlySigners"]["alice"], "BatchPermitV2": VECTOR["testOnlySigners"]["service"]}
    for primary_type, expected_signer in signers.items():
        full_message = {
            "types": {"EIP712Domain": DOMAIN, primary_type: TYPES[primary_type]},
            "primaryType": primary_type,
            "domain": {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, **{k: domain[k] for k in ("chainId", "verifyingContract")}},
            "message": objects[primary_type],
        }
        recovered = Account.recover_message(encode_typed_data(full_message=full_message), signature=VECTOR["signatures"][primary_type])
        assert recovered == expected_signer
    for intent in VECTOR["intents"]:
        signed_fields = {key: value for key, value in intent.items() if key != "role"}
        full_message = {
            "types": {"EIP712Domain": DOMAIN, "IntentV2": TYPES["IntentV2"]}, "primaryType": "IntentV2",
            "domain": {"name": DOMAIN_NAME, "version": DOMAIN_VERSION, "chainId": domain["chainId"], "verifyingContract": domain["verifyingContract"]},
            "message": signed_fields,
        }
        assert Account.recover_message(encode_typed_data(full_message=full_message), signature=VECTOR["signatures"]["intents"][intent["intentId"]]) == VECTOR["testOnlySigners"][intent["role"]]


def test_domain_and_batch_commitment_mutations_change_python_digest():
    for mutation in VECTOR["mutationVectors"]:
        domain = mutation["domain"]
        actual = digest(
            mutation["primaryType"], mutation["message"],
            chain_id=domain["chainId"], verifying_contract=domain["verifyingContract"],
        )
        assert actual == mutation["digest"], mutation["name"]
        assert actual != VECTOR["digests"][mutation["primaryType"]], mutation["name"]


def test_fill_leaves_and_root_match_fixed_batch_vector():
    batch_id = VECTOR["batch"]["batchId"]
    leaves = [fill_leaf(batch_id, f["fillIndex"], f["buyIntentId"], f["sellIntentId"], f["quantityBaseAtoms"], f["priceQuoteAtomsPerBaseAtom"], f["quoteAmountAtoms"]) for f in VECTOR["fills"]]
    assert ["0x" + leaf.hex() for leaf in leaves] == VECTOR["fillLeaves"]
    assert "0x" + fills_root(leaves).hex() == VECTOR["fillsRoot"] == VECTOR["batch"]["fillsHash"]
    assert "0x" + intent_root(VECTOR["intentDigests"]).hex() == VECTOR["intentRoot"] == VECTOR["batch"]["intentRoot"]
    assert "0x" + ordered_record_root(VECTOR["proofEvidence"], proof_evidence_leaf).hex() == VECTOR["proofEvidenceRoot"]
    assert "0x" + ordered_record_root(VECTOR["intentChecks"], intent_check_leaf).hex() == VECTOR["intentCheckRoot"]
