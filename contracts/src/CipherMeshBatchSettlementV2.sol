// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {Ownable} from "@openzeppelin/contracts/access/Ownable.sol";

/// @notice Test-token, non-custodial, atomic multi-user DvP for Private Settlement.
/// @dev The service permit attests to off-chain EZKL verification and policy
///      checks. This contract commits and verifies those attestations but does
///      not verify an EZKL proof.
contract CipherMeshBatchSettlementV2 is EIP712, ReentrancyGuard, Ownable {
    using SafeERC20 for IERC20;

    uint256 public constant MAX_INTENTS = 8;
    uint256 public constant MAX_FILLS = 16;
    uint256 public constant MIN_INTENTS = 3;
    uint256 public constant MAX_BATCH_TTL = 2 hours;
    uint256 public constant MAX_PERMIT_GRACE = 15 minutes;
    bytes32 public constant PAIR_TYPEHASH = keccak256("CIPHERMESH_PRIVATE_SETTLEMENT_PAIR_V2");
    bytes32 public constant INTENT_ID_TYPEHASH = keccak256("IntentIdV2(address owner,bytes32 pairId,uint256 nonce)");
    bytes32 public constant INTENT_TYPEHASH = keccak256(
        "IntentV2(bytes32 intentId,address owner,bytes32 pairId,address baseToken,address quoteToken,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 maxPayAtoms,uint256 minReceiveAtoms,uint256 nonce,uint256 deadline,bytes32 policyHash)"
    );
    bytes32 public constant FILL_TYPEHASH = keccak256(
        "FillV2(bytes32 batchId,uint256 fillIndex,bytes32 buyIntentId,bytes32 sellIntentId,uint256 quantityBaseAtoms,uint256 priceQuoteAtomsPerBaseAtom,uint256 quoteAmountAtoms)"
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
    bytes32 public constant PROOF_EVIDENCE_TYPEHASH = keccak256(
        "ProofEvidenceV2(bytes32 intentId,bytes32 proofDigest,bytes32 manifestDigest,bytes32 circuitVersionHash,bytes32 modelVersionHash,bytes32 publicInstancesDigest,uint8 signal,bytes32 verifierBuildHash,bytes32 verificationRecordDigest,uint64 verifiedAt,uint64 expiresAt)"
    );
    bytes32 public constant INTENT_CHECK_TYPEHASH = keccak256(
        "IntentCheckV2(bytes32 intentId,bytes32 intentDigest,bytes32 proofEvidenceDigest,address recoveredSigner,uint8 signal,uint8 side,uint256 quantityBaseAtoms,uint256 limitPriceQuoteAtomsPerBaseAtom,uint256 nonce,uint64 intentDeadline,bytes32 policyHash,bytes32 policyVersionHash,uint8 outcome)"
    );

    struct IntentV2 {
        bytes32 intentId;
        address owner;
        bytes32 pairId;
        address baseToken;
        address quoteToken;
        uint8 side; // 0 BUY, 1 SELL
        uint256 quantityBaseAtoms;
        uint256 limitPriceQuoteAtomsPerBaseAtom;
        uint256 maxPayAtoms;
        uint256 minReceiveAtoms;
        uint256 nonce;
        uint256 deadline;
        bytes32 policyHash;
    }

    struct ProofEvidenceV2 {
        bytes32 intentId;
        bytes32 proofDigest;
        bytes32 manifestDigest;
        bytes32 circuitVersionHash;
        bytes32 modelVersionHash;
        bytes32 publicInstancesDigest;
        uint8 signal;
        bytes32 verifierBuildHash;
        bytes32 verificationRecordDigest;
        uint64 verifiedAt;
        uint64 expiresAt;
    }

    struct IntentCheckV2 {
        bytes32 intentId;
        bytes32 intentDigest;
        bytes32 proofEvidenceDigest;
        address recoveredSigner;
        uint8 signal;
        uint8 side;
        uint256 quantityBaseAtoms;
        uint256 limitPriceQuoteAtomsPerBaseAtom;
        uint256 nonce;
        uint64 intentDeadline;
        bytes32 policyHash;
        bytes32 policyVersionHash;
        uint8 outcome;
    }

    struct FillV2 {
        bytes32 batchId;
        uint256 fillIndex;
        bytes32 buyIntentId;
        bytes32 sellIntentId;
        uint256 quantityBaseAtoms;
        uint256 priceQuoteAtomsPerBaseAtom;
        uint256 quoteAmountAtoms;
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

    enum BatchStatus { None, Settled }

    IERC20 public immutable baseToken;
    IERC20 public immutable quoteToken;
    address public verifierSigner;
    uint256 public verifierEpoch;

    mapping(bytes32 => BatchStatus) public batchStatus;
    mapping(address => mapping(uint256 => bool)) public usedIntentNonce;
    mapping(address => mapping(uint256 => bool)) public usedAllocationNonce;
    mapping(address => mapping(uint256 => bool)) public usedPermitNonce;

    error InvalidBatch();
    error BatchReplay();
    error InvalidIntent();
    error InvalidEvidence();
    error InvalidCheck();
    error InvalidFill(uint8 reason, uint256 index);
    error InvalidAllocation();
    error InvalidPermit();
    error NonceUnavailable();
    error UnauthorizedSignature();
    error UnsupportedAsset();
    error TransferDeltaMismatch();
    error MinimumNotMet();

    event VerifierSignerUpdated(address indexed previousSigner, address indexed newSigner, uint256 indexed verifierEpoch);
    event IntentNonceCancelled(address indexed owner, uint256 indexed nonce);
    event AllocationNonceCancelled(address indexed owner, uint256 indexed nonce);
    event BatchSettled(
        bytes32 indexed batchId,
        bytes32 indexed batchHash,
        bytes32 indexed pairId,
        uint256 clearingPriceQuoteAtomsPerBaseAtom,
        uint256 totalBaseAtoms,
        uint256 totalQuoteAtoms,
        bytes32 fillsHash,
        uint256 participantCount
    );
    event FillSettled(
        bytes32 indexed batchId,
        uint256 indexed fillIndex,
        bytes32 indexed fillDigest,
        bytes32 buyIntentId,
        bytes32 sellIntentId,
        address buyer,
        address seller,
        uint256 quantityBaseAtoms,
        uint256 quoteAmountAtoms
    );

    constructor(address initialOwner, address baseToken_, address quoteToken_, address verifierSigner_)
        EIP712("CipherMeshPrivateSettlement", "2")
        Ownable(initialOwner)
    {
        if (baseToken_ == address(0) || quoteToken_ == address(0) || baseToken_ == quoteToken_) revert UnsupportedAsset();
        baseToken = IERC20(baseToken_);
        quoteToken = IERC20(quoteToken_);
        verifierSigner = verifierSigner_;
        verifierEpoch = 1;
        emit VerifierSignerUpdated(address(0), verifierSigner_, verifierEpoch);
    }

    function pairId() public view returns (bytes32) {
        return keccak256(abi.encode(PAIR_TYPEHASH, block.chainid, address(baseToken), address(quoteToken)));
    }

    function setVerifierSigner(address newSigner) external onlyOwner {
        address previous = verifierSigner;
        verifierSigner = newSigner; // zero revokes service permits until a key is installed
        verifierEpoch += 1;
        emit VerifierSignerUpdated(previous, newSigner, verifierEpoch);
    }

    function cancelIntentNonce(uint256 nonce) external {
        if (usedIntentNonce[msg.sender][nonce]) revert NonceUnavailable();
        usedIntentNonce[msg.sender][nonce] = true;
        emit IntentNonceCancelled(msg.sender, nonce);
    }

    function cancelAllocationNonce(uint256 nonce) external {
        if (usedAllocationNonce[msg.sender][nonce]) revert NonceUnavailable();
        usedAllocationNonce[msg.sender][nonce] = true;
        emit AllocationNonceCancelled(msg.sender, nonce);
    }

    function hashIntent(IntentV2 calldata intent) public view returns (bytes32) {
        return _hashTypedDataV4(_intentStructHash(intent));
    }

    function hashFill(FillV2 calldata fill) public pure returns (bytes32) {
        return _fillStructHash(fill);
    }

    function hashBatch(BatchV2 calldata batch) public view returns (bytes32) {
        return _hashTypedDataV4(_batchStructHash(batch));
    }

    function hashAllocation(UserAllocationApprovalV2 calldata approval) public view returns (bytes32) {
        return _hashTypedDataV4(_allocationStructHash(approval));
    }

    function hashPermit(BatchPermitV2 calldata permit) public view returns (bytes32) {
        return _hashTypedDataV4(_permitStructHash(permit));
    }

    function settleBatch(
        BatchV2 calldata batch,
        IntentV2[] calldata intents,
        bytes[] calldata intentSignatures,
        ProofEvidenceV2[] calldata evidence,
        IntentCheckV2[] calldata checks,
        FillV2[] calldata fills,
        UserAllocationApprovalV2[] calldata approvals,
        bytes[] calldata allocationSignatures,
        BatchPermitV2 calldata permit,
        bytes calldata serviceSignature
    ) external nonReentrant returns (bytes32 batchHash) {
        uint256 intentCount = intents.length;
        uint256 fillCount = fills.length;
        if (batch.batchId == bytes32(0) || batch.matcherVersion == bytes32(0)) revert InvalidBatch();
        if (batchStatus[batch.batchId] != BatchStatus.None) revert BatchReplay();
        if (intentCount < MIN_INTENTS || intentCount > MAX_INTENTS || fillCount == 0 || fillCount > MAX_FILLS) revert InvalidBatch();
        if (intentSignatures.length != intentCount || evidence.length != intentCount || checks.length != intentCount || approvals.length != intentCount || allocationSignatures.length != intentCount) revert InvalidBatch();
        if (batch.baseToken != address(baseToken) || batch.quoteToken != address(quoteToken) || batch.baseToken == batch.quoteToken || batch.pairId != pairId()) revert UnsupportedAsset();
        if (block.timestamp >= batch.deadline || batch.deadline > block.timestamp + MAX_BATCH_TTL || batch.totalBaseAtoms == 0 || batch.clearingPriceQuoteAtomsPerBaseAtom == 0) revert InvalidBatch();

        (bytes32[] memory intentDigests, bytes32 evidenceRoot, bytes32 checkRoot) = _validateIntentsEvidenceChecks(
            intents, intentSignatures, evidence, checks, batch.deadline
        );
        if (_root(intentDigests) != batch.intentRoot || evidenceRoot != batch.proofEvidenceRoot || checkRoot != batch.intentCheckRoot) revert InvalidBatch();

        bytes32[] memory fillLeaves = new bytes32[](fillCount);
        uint256[] memory baseDebits = new uint256[](intentCount);
        uint256[] memory baseCredits = new uint256[](intentCount);
        uint256[] memory quoteDebits = new uint256[](intentCount);
        uint256[] memory quoteCredits = new uint256[](intentCount);
        (uint256 totalBase, uint256 totalQuote) = _validateFills(
            batch, intents, fills, fillLeaves, baseDebits, baseCredits, quoteDebits, quoteCredits
        );
        if (totalBase != batch.totalBaseAtoms || _root(fillLeaves) != batch.fillsHash) revert InvalidBatch();

        batchHash = hashBatch(batch);
        _validateAllocations(
            batchHash, intents, fills, fillLeaves, approvals, allocationSignatures,
            baseDebits, baseCredits, quoteDebits, quoteCredits, batch.deadline
        );
        _validatePermit(batchHash, batch, permit, serviceSignature);

        // Effects precede external token calls. A failed token operation reverts
        // these writes together with every earlier transfer in this transaction.
        batchStatus[batch.batchId] = BatchStatus.Settled;
        for (uint256 i; i < intentCount; ++i) {
            usedIntentNonce[intents[i].owner][intents[i].nonce] = true;
            usedAllocationNonce[approvals[i].owner][approvals[i].nonce] = true;
        }
        usedPermitNonce[verifierSigner][permit.permitNonce] = true;

        for (uint256 i; i < fillCount; ++i) {
            FillV2 calldata fill = fills[i];
            uint256 buyerIndex = _findIntent(intents, fill.buyIntentId);
            uint256 sellerIndex = _findIntent(intents, fill.sellIntentId);
            address buyer = intents[buyerIndex].owner;
            address seller = intents[sellerIndex].owner;
            _exactTransferFrom(quoteToken, buyer, seller, fill.quoteAmountAtoms);
            _exactTransferFrom(baseToken, seller, buyer, fill.quantityBaseAtoms);
            emit FillSettled(batch.batchId, fill.fillIndex, fillLeaves[i], fill.buyIntentId, fill.sellIntentId, buyer, seller, fill.quantityBaseAtoms, fill.quoteAmountAtoms);
        }
        emit BatchSettled(batch.batchId, batchHash, batch.pairId, batch.clearingPriceQuoteAtomsPerBaseAtom, totalBase, totalQuote, batch.fillsHash, intentCount);
    }

    function _validateIntentsEvidenceChecks(
        IntentV2[] calldata intents,
        bytes[] calldata intentSignatures,
        ProofEvidenceV2[] calldata evidence,
        IntentCheckV2[] calldata checks,
        uint256 batchDeadline
    ) private view returns (bytes32[] memory intentDigests, bytes32 evidenceRoot, bytes32 checkRoot) {
        uint256 count = intents.length;
        intentDigests = new bytes32[](count);
        bytes32[] memory evidenceLeaves = new bytes32[](count);
        bytes32[] memory checkLeaves = new bytes32[](count);
        bytes32 previousIntentId;
        for (uint256 i; i < count; ++i) {
            IntentV2 calldata intent = intents[i];
            if (intent.owner == address(0) || intent.side > 1 || intent.intentId == bytes32(0) || intent.quantityBaseAtoms == 0 || intent.limitPriceQuoteAtomsPerBaseAtom == 0) revert InvalidIntent();
            if (intent.baseToken != address(baseToken) || intent.quoteToken != address(quoteToken) || intent.pairId != pairId()) revert UnsupportedAsset();
            if (intent.intentId != keccak256(abi.encode(INTENT_ID_TYPEHASH, intent.owner, intent.pairId, intent.nonce))) revert InvalidIntent();
            if (i != 0 && intent.intentId <= previousIntentId) revert InvalidIntent();
            for (uint256 j; j < i; ++j) if (intents[j].owner == intent.owner) revert InvalidIntent(); // one active intent per wallet/batch
            if (block.timestamp >= intent.deadline || intent.deadline < batchDeadline) revert InvalidIntent();
            if (intent.policyHash == bytes32(0) || usedIntentNonce[intent.owner][intent.nonce]) revert NonceUnavailable();
            bytes32 intentDigest = _hashTypedDataV4(_intentStructHash(intent));
            if (ECDSA.recover(intentDigest, intentSignatures[i]) != intent.owner) revert UnauthorizedSignature();
            intentDigests[i] = intentDigest;
            previousIntentId = intent.intentId;

            ProofEvidenceV2 calldata proof = evidence[i];
            if (proof.intentId != intent.intentId || proof.signal > 2 || proof.proofDigest == bytes32(0) || proof.manifestDigest == bytes32(0) || proof.circuitVersionHash == bytes32(0) || proof.modelVersionHash == bytes32(0) || proof.publicInstancesDigest == bytes32(0) || proof.verifierBuildHash == bytes32(0) || proof.verificationRecordDigest == bytes32(0)) revert InvalidEvidence();
            if (proof.verifiedAt > block.timestamp || proof.expiresAt <= block.timestamp || proof.expiresAt < batchDeadline) revert InvalidEvidence();
            bytes32 proofDigest = _proofEvidenceHash(proof);
            evidenceLeaves[i] = proofDigest;

            IntentCheckV2 calldata check = checks[i];
            uint8 expectedSignal = intent.side == 0 ? 1 : 2;
            if (check.intentId != intent.intentId || check.intentDigest != intentDigest || check.proofEvidenceDigest != proofDigest || check.recoveredSigner != intent.owner) revert InvalidCheck();
            if (check.signal != proof.signal || check.signal != expectedSignal || check.side != intent.side || check.quantityBaseAtoms != intent.quantityBaseAtoms || check.limitPriceQuoteAtomsPerBaseAtom != intent.limitPriceQuoteAtomsPerBaseAtom || check.nonce != intent.nonce || check.intentDeadline != intent.deadline || check.policyHash != intent.policyHash || check.policyVersionHash == bytes32(0) || check.outcome != 1) revert InvalidCheck();
            checkLeaves[i] = _intentCheckHash(check);
        }
        evidenceRoot = _root(evidenceLeaves);
        checkRoot = _root(checkLeaves);
    }

    function _validateFills(
        BatchV2 calldata batch,
        IntentV2[] calldata intents,
        FillV2[] calldata fills,
        bytes32[] memory fillLeaves,
        uint256[] memory baseDebits,
        uint256[] memory baseCredits,
        uint256[] memory quoteDebits,
        uint256[] memory quoteCredits
    ) private view returns (uint256 totalBase, uint256 totalQuote) {
        uint256 buyCount;
        uint256 sellCount;
        for (uint256 i; i < intents.length; ++i) {
            if (intents[i].side == 0) ++buyCount; else ++sellCount;
        }
        if (buyCount < 2 || sellCount == 0) revert InvalidBatch();
        for (uint256 i; i < fills.length; ++i) {
            FillV2 calldata fill = fills[i];
            if (fill.batchId != batch.batchId || fill.fillIndex != i || fill.quantityBaseAtoms == 0 || fill.priceQuoteAtomsPerBaseAtom != batch.clearingPriceQuoteAtomsPerBaseAtom) revert InvalidFill(1, i);
            uint256 buyerIndex = _findIntent(intents, fill.buyIntentId);
            uint256 sellerIndex = _findIntent(intents, fill.sellIntentId);
            IntentV2 calldata buyer = intents[buyerIndex];
            IntentV2 calldata seller = intents[sellerIndex];
            if (buyer.side != 0 || seller.side != 1 || buyer.owner == seller.owner) revert InvalidFill(2, i);
            if (buyer.limitPriceQuoteAtomsPerBaseAtom < fill.priceQuoteAtomsPerBaseAtom || seller.limitPriceQuoteAtomsPerBaseAtom > fill.priceQuoteAtomsPerBaseAtom) revert InvalidFill(3, i);
            if (fill.quoteAmountAtoms != fill.quantityBaseAtoms * fill.priceQuoteAtomsPerBaseAtom) revert InvalidFill(4, i);
            baseCredits[buyerIndex] += fill.quantityBaseAtoms;
            quoteDebits[buyerIndex] += fill.quoteAmountAtoms;
            baseDebits[sellerIndex] += fill.quantityBaseAtoms;
            quoteCredits[sellerIndex] += fill.quoteAmountAtoms;
            totalBase += fill.quantityBaseAtoms;
            totalQuote += fill.quoteAmountAtoms;
            fillLeaves[i] = _fillStructHash(fill);
        }
        uint256 buyerBaseTotal;
        uint256 sellerBaseTotal;
        uint256 buyerQuoteTotal;
        uint256 sellerQuoteTotal;
        for (uint256 i; i < intents.length; ++i) {
            if (baseCredits[i] > intents[i].quantityBaseAtoms || baseDebits[i] > intents[i].quantityBaseAtoms) revert InvalidFill(5, i);
            if (intents[i].side == 0) {
                buyerBaseTotal += baseCredits[i];
                buyerQuoteTotal += quoteDebits[i];
            } else {
                sellerBaseTotal += baseDebits[i];
                sellerQuoteTotal += quoteCredits[i];
            }
        }
        if (totalBase == 0 || buyerBaseTotal != sellerBaseTotal || buyerQuoteTotal != sellerQuoteTotal || totalQuote != buyerQuoteTotal) revert InvalidFill(6, 0);
    }

    function _validateAllocations(
        bytes32 batchHash_,
        IntentV2[] calldata intents,
        FillV2[] calldata fills,
        bytes32[] memory fillLeaves,
        UserAllocationApprovalV2[] calldata approvals,
        bytes[] calldata allocationSignatures,
        uint256[] memory baseDebits,
        uint256[] memory baseCredits,
        uint256[] memory quoteDebits,
        uint256[] memory quoteCredits,
        uint256 batchDeadline
    ) private view {
        for (uint256 i; i < intents.length; ++i) {
            IntentV2 calldata intent = intents[i];
            UserAllocationApprovalV2 calldata approval = approvals[i];
            if (approval.batchHash != batchHash_ || approval.owner != intent.owner || approval.side != intent.side) revert InvalidAllocation();
            if (approval.baseDebitAtoms != baseDebits[i] || approval.baseCreditAtoms != baseCredits[i] || approval.quoteDebitAtoms != quoteDebits[i] || approval.quoteCreditAtoms != quoteCredits[i]) revert InvalidAllocation();
            if (approval.maxPayAtoms != intent.maxPayAtoms || approval.minReceiveAtoms != intent.minReceiveAtoms) revert InvalidAllocation();
            if (approval.deadline < batchDeadline || approval.deadline > batchDeadline + MAX_PERMIT_GRACE || block.timestamp >= approval.deadline || usedAllocationNonce[approval.owner][approval.nonce]) revert NonceUnavailable();
            if (approval.allocationDigest != _allocationRoot(approval.owner, intents, fills, fillLeaves)) revert InvalidAllocation();
            uint256 paid = intent.side == 0 ? approval.quoteDebitAtoms : approval.baseDebitAtoms;
            uint256 received = intent.side == 0 ? approval.baseCreditAtoms : approval.quoteCreditAtoms;
            if (paid > approval.maxPayAtoms || (received != 0 && received < approval.minReceiveAtoms)) revert MinimumNotMet();
            if (ECDSA.recover(_hashTypedDataV4(_allocationStructHash(approval)), allocationSignatures[i]) != approval.owner) revert UnauthorizedSignature();
        }
    }

    function _validatePermit(bytes32 batchHash_, BatchV2 calldata batch, BatchPermitV2 calldata permit, bytes calldata signature) private view {
        if (verifierSigner == address(0) || permit.policyHash == bytes32(0) || permit.verifierEpoch != verifierEpoch || permit.batchHash != batchHash_ || permit.proofEvidenceRoot != batch.proofEvidenceRoot || permit.intentCheckRoot != batch.intentCheckRoot) revert InvalidPermit();
        if (permit.issuedAt > block.timestamp || block.timestamp >= permit.deadline || permit.deadline < batch.deadline || permit.deadline > batch.deadline + MAX_PERMIT_GRACE || usedPermitNonce[verifierSigner][permit.permitNonce]) revert NonceUnavailable();
        if (ECDSA.recover(_hashTypedDataV4(_permitStructHash(permit)), signature) != verifierSigner) revert UnauthorizedSignature();
    }

    function _allocationRoot(address owner_, IntentV2[] calldata intents, FillV2[] calldata fills, bytes32[] memory fillLeaves) private pure returns (bytes32) {
        bytes32[] memory scratch = new bytes32[](fills.length);
        uint256 count;
        for (uint256 i; i < fills.length; ++i) {
            uint256 buyIndex = _findIntent(intents, fills[i].buyIntentId);
            uint256 sellIndex = _findIntent(intents, fills[i].sellIntentId);
            if (intents[buyIndex].owner == owner_ || intents[sellIndex].owner == owner_) scratch[count++] = fillLeaves[i];
        }
        bytes32[] memory exact = new bytes32[](count);
        for (uint256 i; i < count; ++i) exact[i] = scratch[i];
        return _root(exact);
    }

    function _findIntent(IntentV2[] calldata intents, bytes32 id) private pure returns (uint256) {
        for (uint256 i; i < intents.length; ++i) if (intents[i].intentId == id) return i;
        revert InvalidFill(7, 0);
    }

    function _exactTransferFrom(IERC20 token, address from, address to, uint256 amount) private {
        if (amount == 0 || from == to) revert InvalidFill(8, 0);
        uint256 fromBefore = token.balanceOf(from);
        uint256 toBefore = token.balanceOf(to);
        token.safeTransferFrom(from, to, amount);
        uint256 fromAfter = token.balanceOf(from);
        uint256 toAfter = token.balanceOf(to);
        if (fromAfter > fromBefore || toAfter < toBefore || fromBefore - fromAfter != amount || toAfter - toBefore != amount) revert TransferDeltaMismatch();
    }

    function _intentStructHash(IntentV2 calldata intent) private pure returns (bytes32) {
        return keccak256(abi.encode(INTENT_TYPEHASH, intent.intentId, intent.owner, intent.pairId, intent.baseToken, intent.quoteToken, intent.side, intent.quantityBaseAtoms, intent.limitPriceQuoteAtomsPerBaseAtom, intent.maxPayAtoms, intent.minReceiveAtoms, intent.nonce, intent.deadline, intent.policyHash));
    }

    function _proofEvidenceHash(ProofEvidenceV2 calldata proof) private pure returns (bytes32) {
        return keccak256(abi.encode(PROOF_EVIDENCE_TYPEHASH, proof.intentId, proof.proofDigest, proof.manifestDigest, proof.circuitVersionHash, proof.modelVersionHash, proof.publicInstancesDigest, proof.signal, proof.verifierBuildHash, proof.verificationRecordDigest, proof.verifiedAt, proof.expiresAt));
    }

    function _intentCheckHash(IntentCheckV2 calldata check) private pure returns (bytes32) {
        return keccak256(abi.encode(INTENT_CHECK_TYPEHASH, check.intentId, check.intentDigest, check.proofEvidenceDigest, check.recoveredSigner, check.signal, check.side, check.quantityBaseAtoms, check.limitPriceQuoteAtomsPerBaseAtom, check.nonce, check.intentDeadline, check.policyHash, check.policyVersionHash, check.outcome));
    }

    function _fillStructHash(FillV2 calldata fill) private pure returns (bytes32) {
        return keccak256(abi.encode(FILL_TYPEHASH, fill.batchId, fill.fillIndex, fill.buyIntentId, fill.sellIntentId, fill.quantityBaseAtoms, fill.priceQuoteAtomsPerBaseAtom, fill.quoteAmountAtoms));
    }

    function _batchStructHash(BatchV2 calldata batch) private pure returns (bytes32) {
        return keccak256(abi.encode(BATCH_TYPEHASH, batch.batchId, batch.pairId, batch.baseToken, batch.quoteToken, batch.clearingPriceQuoteAtomsPerBaseAtom, batch.totalBaseAtoms, batch.fillsHash, batch.intentRoot, batch.proofEvidenceRoot, batch.intentCheckRoot, batch.deadline, batch.matcherVersion));
    }

    function _allocationStructHash(UserAllocationApprovalV2 calldata approval) private pure returns (bytes32) {
        return keccak256(abi.encode(ALLOCATION_TYPEHASH, approval.batchHash, approval.owner, approval.allocationDigest, approval.side, approval.baseDebitAtoms, approval.baseCreditAtoms, approval.quoteDebitAtoms, approval.quoteCreditAtoms, approval.maxPayAtoms, approval.minReceiveAtoms, approval.nonce, approval.deadline));
    }

    function _permitStructHash(BatchPermitV2 calldata permit) private pure returns (bytes32) {
        return keccak256(abi.encode(PERMIT_TYPEHASH, permit.batchHash, permit.proofEvidenceRoot, permit.intentCheckRoot, permit.policyHash, permit.verifierEpoch, permit.permitNonce, permit.issuedAt, permit.deadline));
    }

    function _root(bytes32[] memory leaves) private pure returns (bytes32) {
        return keccak256(abi.encode(leaves));
    }
}
