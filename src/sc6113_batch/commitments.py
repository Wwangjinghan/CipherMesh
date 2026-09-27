"""ABI-encoded V2 leaf hashes. Arrays are sorted by their explicit index."""

from eth_abi import encode
from eth_utils import keccak

FILL_TYPE = "FillV2(bytes32 batchId,uint256 fillIndex,bytes32 buyIntentId,bytes32 sellIntentId,uint256 quantityBaseAtoms,uint256 priceQuoteAtomsPerBaseAtom,uint256 quoteAmountAtoms)"
FILL_TYPEHASH = keccak(text=FILL_TYPE)
PROOF_EVIDENCE_TYPE = "ProofEvidenceV2(bytes32 intentId,bytes32 proofDigest,bytes32 manifestDigest,bytes32 circuitVersionHash,bytes32 modelVersionHash,bytes32 publicInstancesDigest,uint8 signal,bytes32 verifierBuildHash,bytes32 verificationRecordDigest,uint64 verifiedAt,uint64 expiresAt)"
INTENT_CHECK_TYPE = "IntentCheckV2(bytes32 intentId,bytes32 intentDigest,bytes32 proofEvidenceDigest,address recoveredSigner,uint8 signal,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 nonce,uint64 intentDeadline,bytes32 policyHash,bytes32 policyVersionHash,uint8 outcome)"


def _b32(value: str) -> bytes:
    raw = bytes.fromhex(value.removeprefix("0x"))
    if len(raw) != 32:
        raise ValueError("EXPECTED_BYTES32")
    return raw


def bytes32_array_root(leaves: list[bytes] | tuple[bytes, ...]) -> bytes:
    return keccak(encode(["bytes32[]"], [list(leaves)]))


def intent_root(intent_digests_by_id: dict[str, str]) -> bytes:
    ordered = [intent_digests_by_id[key] for key in sorted(intent_digests_by_id, key=lambda item: bytes.fromhex(item.removeprefix("0x")))]
    return bytes32_array_root([_b32(value) for value in ordered])


def proof_evidence_leaf(record: dict) -> bytes:
    values = [
        keccak(text=PROOF_EVIDENCE_TYPE), _b32(record["intentId"]), _b32(record["proofDigest"]),
        _b32(record["manifestDigest"]), _b32(record["circuitVersionHash"]), _b32(record["modelVersionHash"]),
        _b32(record["publicInstancesDigest"]), record["signal"], _b32(record["verifierBuildHash"]),
        _b32(record["verificationRecordDigest"]), record["verifiedAt"], record["expiresAt"],
    ]
    return keccak(encode(["bytes32", "bytes32", "bytes32", "bytes32", "bytes32", "bytes32", "bytes32", "uint8", "bytes32", "bytes32", "uint64", "uint64"], values))


def intent_check_leaf(record: dict) -> bytes:
    values = [
        keccak(text=INTENT_CHECK_TYPE), _b32(record["intentId"]), _b32(record["intentDigest"]),
        _b32(record["proofEvidenceDigest"]), record["recoveredSigner"], record["signal"], record["side"],
        record["quantityBaseAtoms"], record["limitPriceQuoteAtomsPerBaseAtom"], record["nonce"],
        record["intentDeadline"], _b32(record["policyHash"]), _b32(record["policyVersionHash"]), record["outcome"],
    ]
    return keccak(encode(["bytes32", "bytes32", "bytes32", "bytes32", "address", "uint8", "uint8", "uint256", "uint256", "uint256", "uint64", "bytes32", "bytes32", "uint8"], values))


def ordered_record_root(records: list[dict], leaf_function) -> bytes:
    ordered = sorted(records, key=lambda row: bytes.fromhex(row["intentId"].removeprefix("0x")))
    return bytes32_array_root([leaf_function(row) for row in ordered])


def fill_leaf(batch_id: str, index: int, buy_intent_id: str, sell_intent_id: str, quantity: int, price: int, quote: int) -> bytes:
    return keccak(encode(
        ["bytes32", "bytes32", "uint256", "bytes32", "bytes32", "uint256", "uint256", "uint256"],
        [FILL_TYPEHASH, _b32(batch_id), index, _b32(buy_intent_id), _b32(sell_intent_id), quantity, price, quote],
    ))


def fills_root(leaves: list[bytes] | tuple[bytes, ...]) -> bytes:
    """keccak256(abi.encode(bytes32[] leaves)); empty arrays are valid but no-cross."""
    return bytes32_array_root(leaves)
