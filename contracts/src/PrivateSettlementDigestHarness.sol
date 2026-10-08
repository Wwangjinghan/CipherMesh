// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";

/// @notice Digest-only cross-language vector harness. It holds no funds and
///         cannot settle, approve, withdraw, or mutate protocol state.
contract PrivateSettlementDigestHarness is EIP712 {
    struct IntentV2 {
        bytes32 intentId;
        address owner;
        bytes32 pairId;
        address baseToken;
        address quoteToken;
        uint8 side;
        uint256 quantityBaseAtoms;
        uint256 limitPriceQuoteAtomsPerBaseAtom;
        uint256 maxPayAtoms;
        uint256 minReceiveAtoms;
        uint256 nonce;
        uint256 deadline;
        bytes32 policyHash;
    }

    struct BatchV2 {
        bytes32 batchId;
        bytes32 pairId;
        address baseToken;
        address quoteToken;
        uint256 clearingPriceQuoteAtomsPerBaseAtom;
        uint256 totalBaseAtoms;
        bytes32 fillsHash;
        bytes32 intentRoot;
        bytes32 proofEvidenceRoot;
        bytes32 intentCheckRoot;
        uint256 deadline;
        bytes32 matcherVersion;
    }

    struct UserAllocationApprovalV2 {
        bytes32 batchHash;
        address owner;
        bytes32 allocationDigest;
        uint8 side;
        uint256 baseDebitAtoms;
        uint256 baseCreditAtoms;
        uint256 quoteDebitAtoms;
        uint256 quoteCreditAtoms;
        uint256 maxPayAtoms;
        uint256 minReceiveAtoms;
        uint256 nonce;
        uint256 deadline;
    }

    struct BatchPermitV2 {
        bytes32 batchHash;
        bytes32 proofEvidenceRoot;
        bytes32 intentCheckRoot;
        bytes32 policyHash;
        uint256 verifierEpoch;
        uint256 permitNonce;
        uint256 issuedAt;
        uint256 deadline;
    }

    bytes32 public constant INTENT_TYPEHASH = keccak256(
        "IntentV2(bytes32 intentId,address owner,bytes32 pairId,address baseToken,address quoteToken,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 maxPayAtoms,uint256 minReceiveAtoms,uint256 nonce,uint256 deadline,bytes32 policyHash)"
    );

    bytes32 public constant BATCH_TYPEHASH = keccak256(
        "BatchV2(bytes32 batchId,bytes32 pairId,address baseToken,address quoteToken,uint256 clearingPriceQuoteAtomsPerBaseAtom,uint256 totalBaseAtoms,bytes32 fillsHash,bytes32 intentRoot,bytes32 proofEvidenceRoot,bytes32 intentCheckRoot,uint256 deadline,bytes32 matcherVersion)"
    );
    bytes32 public constant ALLOCATION_TYPEHASH = keccak256(
        "UserAllocationApprovalV2(bytes32 batchHash,address owner,bytes32 allocationDigest,uint8 side,uint256 baseDebitAtoms,uint256 baseCreditAtoms,uint256 quoteDebitAtoms,uint256 quoteCreditAtoms,uint256 maxPayAtoms,uint256 minReceiveAtoms,uint256 nonce,uint256 deadline)"
    );
    bytes32 public constant PERMIT_TYPEHASH = keccak256(
        "BatchPermitV2(bytes32 batchHash,bytes32 proofEvidenceRoot,bytes32 intentCheckRoot,bytes32 policyHash,uint256 verifierEpoch,uint256 permitNonce,uint256 issuedAt,uint256 deadline)"
    );
    bytes32 public constant FILL_TYPEHASH = keccak256(
        "FillV2(bytes32 batchId,uint256 fillIndex,bytes32 buyIntentId,bytes32 sellIntentId,uint256 quantityBaseAtoms,uint256 priceQuoteAtomsPerBaseAtom,uint256 quoteAmountAtoms)"
    );

    constructor() EIP712("CipherMeshPrivateSettlement", "2") {}

    function hashFill(
        bytes32 batchId, uint256 fillIndex, bytes32 buyIntentId, bytes32 sellIntentId,
        uint256 quantityBaseAtoms, uint256 priceQuoteAtomsPerBaseAtom, uint256 quoteAmountAtoms
    ) external pure returns (bytes32) {
        return keccak256(abi.encode(
            FILL_TYPEHASH, batchId, fillIndex, buyIntentId, sellIntentId,
            quantityBaseAtoms, priceQuoteAtomsPerBaseAtom, quoteAmountAtoms
        ));
    }

    function hashFillLeaves(bytes32[] calldata leaves) external pure returns (bytes32) {
        return keccak256(abi.encode(leaves));
    }

    function hashIntentDigests(bytes32[] calldata sortedIntentDigests) external pure returns (bytes32) {
        return keccak256(abi.encode(sortedIntentDigests));
    }

    function hashIntent(IntentV2 calldata i) external view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(
            INTENT_TYPEHASH, i.intentId, i.owner, i.pairId, i.baseToken, i.quoteToken,
            i.side, i.quantityBaseAtoms, i.limitPriceQuoteAtomsPerBaseAtom,
            i.maxPayAtoms, i.minReceiveAtoms, i.nonce, i.deadline, i.policyHash
        )));
    }

    function hashBatch(BatchV2 calldata b) external view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(
            BATCH_TYPEHASH, b.batchId, b.pairId, b.baseToken, b.quoteToken,
            b.clearingPriceQuoteAtomsPerBaseAtom, b.totalBaseAtoms, b.fillsHash,
            b.intentRoot, b.proofEvidenceRoot, b.intentCheckRoot, b.deadline, b.matcherVersion
        )));
    }

    function hashAllocation(UserAllocationApprovalV2 calldata a) external view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(
            ALLOCATION_TYPEHASH, a.batchHash, a.owner, a.allocationDigest, a.side,
            a.baseDebitAtoms, a.baseCreditAtoms, a.quoteDebitAtoms, a.quoteCreditAtoms,
            a.maxPayAtoms, a.minReceiveAtoms, a.nonce, a.deadline
        )));
    }

    function hashPermit(BatchPermitV2 calldata p) external view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(
            PERMIT_TYPEHASH, p.batchHash, p.proofEvidenceRoot, p.intentCheckRoot, p.policyHash, p.verifierEpoch,
            p.permitNonce, p.issuedAt, p.deadline
        )));
    }
}
