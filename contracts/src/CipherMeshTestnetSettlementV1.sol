// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/// @notice Test-asset-only atomic DvP. It does not route the residual externally.
contract CipherMeshTestnetSettlementV1 is EIP712, ReentrancyGuard {
    using SafeERC20 for IERC20;

    struct SettlementPlanV1 {
        bytes32 settlementId;
        bytes32 coordinationDigest;
        address buyer;
        address seller;
        address baseToken;
        address quoteToken;
        uint256 baseAmount;
        uint256 quoteAmount;
        uint256 residualBaseAmount;
        uint256 deadline;
        uint256 buyerNonce;
        uint256 sellerNonce;
        bytes32 mechanismVersion;
    }

    bytes32 public constant SETTLEMENT_PLAN_TYPEHASH = keccak256(
        "SettlementPlanV1(bytes32 settlementId,bytes32 coordinationDigest,address buyer,address seller,address baseToken,address quoteToken,uint256 baseAmount,uint256 quoteAmount,uint256 residualBaseAmount,uint256 deadline,uint256 buyerNonce,uint256 sellerNonce,bytes32 mechanismVersion)"
    );

    mapping(bytes32 => bool) public processedPlan;
    mapping(address => mapping(uint256 => bool)) public usedNonce;

    event SettlementExecuted(
        bytes32 indexed planDigest,
        bytes32 indexed settlementId,
        bytes32 coordinationDigest,
        address indexed buyer,
        address seller,
        address baseToken,
        address quoteToken,
        uint256 baseAmount,
        uint256 quoteAmount,
        uint256 residualBaseAmount,
        bytes32 mechanismVersion
    );

    constructor() EIP712("CipherMeshTestnetSettlement", "1") {}

    function hashPlan(SettlementPlanV1 calldata plan) public view returns (bytes32) {
        bytes32 structHash = keccak256(abi.encode(
            SETTLEMENT_PLAN_TYPEHASH,
            plan.settlementId,
            plan.coordinationDigest,
            plan.buyer,
            plan.seller,
            plan.baseToken,
            plan.quoteToken,
            plan.baseAmount,
            plan.quoteAmount,
            plan.residualBaseAmount,
            plan.deadline,
            plan.buyerNonce,
            plan.sellerNonce,
            plan.mechanismVersion
        ));
        return _hashTypedDataV4(structHash);
    }

    function settle(
        SettlementPlanV1 calldata plan,
        bytes calldata buyerSignature,
        bytes calldata sellerSignature
    ) external nonReentrant {
        require(block.timestamp < plan.deadline, "PLAN_EXPIRED");
        require(plan.buyer != address(0) && plan.seller != address(0), "ZERO_PRINCIPAL");
        require(plan.baseToken != plan.quoteToken, "IDENTICAL_TOKENS");
        require(plan.baseAmount > 0 && plan.quoteAmount > 0, "ZERO_AMOUNT");

        bytes32 digest = hashPlan(plan);
        require(!processedPlan[digest], "PLAN_REPLAY");
        require(!usedNonce[plan.buyer][plan.buyerNonce], "BUYER_NONCE_REPLAY");
        require(!usedNonce[plan.seller][plan.sellerNonce], "SELLER_NONCE_REPLAY");
        require(ECDSA.recover(digest, buyerSignature) == plan.buyer, "INVALID_BUYER_SIGNATURE");
        require(ECDSA.recover(digest, sellerSignature) == plan.seller, "INVALID_SELLER_SIGNATURE");

        processedPlan[digest] = true;
        usedNonce[plan.buyer][plan.buyerNonce] = true;
        usedNonce[plan.seller][plan.sellerNonce] = true;

        IERC20(plan.baseToken).safeTransferFrom(plan.seller, plan.buyer, plan.baseAmount);
        IERC20(plan.quoteToken).safeTransferFrom(plan.buyer, plan.seller, plan.quoteAmount);

        emit SettlementExecuted(
            digest, plan.settlementId, plan.coordinationDigest,
            plan.buyer, plan.seller, plan.baseToken, plan.quoteToken,
            plan.baseAmount, plan.quoteAmount, plan.residualBaseAmount,
            plan.mechanismVersion
        );
    }
}
