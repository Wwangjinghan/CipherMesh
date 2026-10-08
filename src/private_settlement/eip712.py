"""Canonical CipherMesh private settlement V2 EIP-712 schemas."""

from eth_account.messages import encode_typed_data

DOMAIN_NAME = "CipherMeshPrivateSettlement"
DOMAIN_VERSION = "2"

DOMAIN = [
    {"name": "name", "type": "string"},
    {"name": "version", "type": "string"},
    {"name": "chainId", "type": "uint256"},
    {"name": "verifyingContract", "type": "address"},
]

TYPES = {
    "IntentV2": [
        {"name": "intentId", "type": "bytes32"},
        {"name": "owner", "type": "address"},
        {"name": "pairId", "type": "bytes32"},
        {"name": "baseToken", "type": "address"},
        {"name": "quoteToken", "type": "address"},
        {"name": "side", "type": "uint8"},
        {"name": "quantityBaseAtoms", "type": "uint256"},
        {"name": "limitPriceQuoteAtomsPerBaseAtom", "type": "uint256"},
        {"name": "maxPayAtoms", "type": "uint256"},
        {"name": "minReceiveAtoms", "type": "uint256"},
        {"name": "nonce", "type": "uint256"},
        {"name": "deadline", "type": "uint256"},
        {"name": "policyHash", "type": "bytes32"},
    ],
    "BatchV2": [
        {"name": "batchId", "type": "bytes32"},
        {"name": "pairId", "type": "bytes32"},
        {"name": "baseToken", "type": "address"},
        {"name": "quoteToken", "type": "address"},
        {"name": "clearingPriceQuoteAtomsPerBaseAtom", "type": "uint256"},
        {"name": "totalBaseAtoms", "type": "uint256"},
        {"name": "fillsHash", "type": "bytes32"},
        {"name": "intentRoot", "type": "bytes32"},
        {"name": "proofEvidenceRoot", "type": "bytes32"},
        {"name": "intentCheckRoot", "type": "bytes32"},
        {"name": "deadline", "type": "uint256"},
        {"name": "matcherVersion", "type": "bytes32"},
    ],
    "UserAllocationApprovalV2": [
        {"name": "batchHash", "type": "bytes32"},
        {"name": "owner", "type": "address"},
        {"name": "allocationDigest", "type": "bytes32"},
        {"name": "side", "type": "uint8"},
        {"name": "baseDebitAtoms", "type": "uint256"},
        {"name": "baseCreditAtoms", "type": "uint256"},
        {"name": "quoteDebitAtoms", "type": "uint256"},
        {"name": "quoteCreditAtoms", "type": "uint256"},
        {"name": "maxPayAtoms", "type": "uint256"},
        {"name": "minReceiveAtoms", "type": "uint256"},
        {"name": "nonce", "type": "uint256"},
        {"name": "deadline", "type": "uint256"},
    ],
    "BatchPermitV2": [
        {"name": "batchHash", "type": "bytes32"},
        {"name": "proofEvidenceRoot", "type": "bytes32"},
        {"name": "intentCheckRoot", "type": "bytes32"},
        {"name": "policyHash", "type": "bytes32"},
        {"name": "verifierEpoch", "type": "uint256"},
        {"name": "permitNonce", "type": "uint256"},
        {"name": "issuedAt", "type": "uint256"},
        {"name": "deadline", "type": "uint256"},
    ],
}


def digest(primary_type: str, value: dict, *, chain_id: int, verifying_contract: str) -> str:
    typed = encode_typed_data(full_message={
        "types": {"EIP712Domain": DOMAIN, primary_type: TYPES[primary_type]},
        "primaryType": primary_type,
        "domain": {
            "name": DOMAIN_NAME, "version": DOMAIN_VERSION,
            "chainId": chain_id, "verifyingContract": verifying_contract,
        },
        "message": value,
    })
    from eth_utils import keccak
    return "0x" + keccak(b"\x19" + typed.version + typed.header + typed.body).hex()
