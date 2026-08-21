"""Explicitly opt-in public Sepolia smoke boundary."""

import os

import pytest

from src.config import load_settings


@pytest.mark.testnet_e2e
def test_public_sepolia_configuration_is_explicit_and_chain_bound():
    required = [
        "TESTNET_RPC_URL", "TESTNET_SETTLEMENT_CONTRACT",
        "TESTNET_BASE_TOKEN_ADDRESS", "TESTNET_QUOTE_TOKEN_ADDRESS",
        "TESTNET_BUYER_ADDRESS", "TESTNET_SELLER_ADDRESS",
        "TESTNET_SUBMITTER_ADDRESS", "TESTNET_SUBMITTER_PRIVATE_KEY",
    ]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        pytest.skip("TESTNET_DEPLOYMENT_BLOCKED: " + ", ".join(missing))
    settings = load_settings("demo-testnet")
    assert settings.testnet_settlement_enabled
    assert settings.testnet_chain_id == 11155111
