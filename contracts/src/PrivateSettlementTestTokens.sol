// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";

/// @dev Local-EVM adversarial token only. Never deploy as a course asset.
contract PrivateSettlementFailingTestToken is ERC20 {
    bool public failTransferFrom;

    constructor(address holder, uint256 supply) ERC20("Failing Private Settlement Test Token", "fTKN") {
        _mint(holder, supply);
    }

    function decimals() public pure override returns (uint8) { return 8; }
    function setFailTransferFrom(bool value) external { failTransferFrom = value; }

    function transferFrom(address from, address to, uint256 value) public override returns (bool) {
        require(!failTransferFrom, "test transferFrom failure");
        return super.transferFrom(from, to, value);
    }
}

/// @dev Attempts a nested settlement during transferFrom to exercise the guard.
contract PrivateSettlementReentrantTestToken is ERC20 {
    address public callbackTarget;
    bytes public callbackData;
    bool public callbackAttempted;
    bool public callbackSucceeded;

    constructor(address holder, uint256 supply) ERC20("Reentrant Private Settlement Test Token", "rTKN") {
        _mint(holder, supply);
    }

    function decimals() public pure override returns (uint8) { return 8; }

    function configureCallback(address target, bytes calldata data) external {
        callbackTarget = target;
        callbackData = data;
        callbackAttempted = false;
        callbackSucceeded = false;
    }

    function transferFrom(address from, address to, uint256 value) public override returns (bool) {
        if (callbackTarget != address(0) && !callbackAttempted) {
            callbackAttempted = true;
            (callbackSucceeded,) = callbackTarget.call(callbackData);
        }
        return super.transferFrom(from, to, value);
    }
}
