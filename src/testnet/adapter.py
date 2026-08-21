"""Sepolia adapter boundary. No fallback to the mock residual router."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from web3 import Web3

from ..config import Settings
from .models import SettlementPlanV1


@dataclass(frozen=True)
class ChainReceipt:
    tx_hash: str
    block_number: int
    block_timestamp: int
    confirmations: int
    event_log_index: int
    event: dict[str, Any]
    balance_deltas: dict[str, int]


class SepoliaAdapter(Protocol):
    async def find_receipt(self, plan_digest: str, tx_hash: str | None) -> ChainReceipt | None: ...
    async def submit(self, plan: SettlementPlanV1, buyer_signature: str, seller_signature: str) -> str: ...


class Web3SepoliaAdapter:
    """Opt-in public RPC implementation; signing key stays process-local."""

    def __init__(self, settings: Settings) -> None:
        if not settings.testnet_settlement_enabled or settings.testnet_rpc_url is None:
            raise ValueError("Sepolia adapter requires the demo-testnet profile")
        self.settings = settings
        self._rpc_url = settings.testnet_rpc_url.get_secret_value()
        artifact = json.loads(Path(settings.testnet_contract_abi_path).read_text(encoding="utf-8"))
        self._abi = artifact.get("abi", artifact)

    def _web3(self) -> Web3:
        web3 = Web3(Web3.HTTPProvider(self._rpc_url, request_kwargs={"timeout": 20}))
        if not web3.is_connected():
            raise RuntimeError("TESTNET_RPC_UNAVAILABLE")
        actual = web3.eth.chain_id
        if actual != self.settings.testnet_chain_id:
            raise RuntimeError(f"TESTNET_CHAIN_ID_MISMATCH:{actual}")
        return web3

    async def submit(self, plan: SettlementPlanV1, buyer_signature: str, seller_signature: str) -> str:
        return await asyncio.to_thread(self._submit_sync, plan, buyer_signature, seller_signature)

    def _submit_sync(self, plan: SettlementPlanV1, buyer_signature: str, seller_signature: str) -> str:
        private_key = os.getenv("TESTNET_SUBMITTER_PRIVATE_KEY", "")
        if not private_key:
            raise RuntimeError("TESTNET_SUBMITTER_PRIVATE_KEY_MISSING")
        web3 = self._web3()
        account = web3.eth.account.from_key(private_key)
        if account.address.lower() != self.settings.testnet_submitter_address.lower():
            raise RuntimeError("TESTNET_SUBMITTER_ADDRESS_MISMATCH")
        contract = web3.eth.contract(
            address=Web3.to_checksum_address(self.settings.testnet_settlement_contract),
            abi=self._abi,
        )
        nonce = web3.eth.get_transaction_count(account.address, "pending")
        transaction = contract.functions.settle(
            plan.message(), bytes.fromhex(buyer_signature[2:]), bytes.fromhex(seller_signature[2:])
        ).build_transaction({
            "from": account.address,
            "nonce": nonce,
            "chainId": self.settings.testnet_chain_id,
            "gas": 500_000,
            "maxFeePerGas": web3.eth.gas_price * 2,
            "maxPriorityFeePerGas": web3.to_wei(1, "gwei"),
        })
        signed = account.sign_transaction(transaction)
        return web3.to_hex(web3.eth.send_raw_transaction(signed.raw_transaction))

    async def find_receipt(self, plan_digest: str, tx_hash: str | None) -> ChainReceipt | None:
        return await asyncio.to_thread(self._find_receipt_sync, plan_digest, tx_hash)

    def _find_receipt_sync(self, plan_digest: str, tx_hash: str | None) -> ChainReceipt | None:
        web3 = self._web3()
        contract = web3.eth.contract(
            address=Web3.to_checksum_address(self.settings.testnet_settlement_contract), abi=self._abi
        )
        receipt = None
        if tx_hash:
            try:
                receipt = web3.eth.get_transaction_receipt(tx_hash)
            except Exception:
                receipt = None
        if receipt is None:
            logs = contract.events.SettlementExecuted().get_logs(
                from_block=max(0, web3.eth.block_number - 50_000),
                argument_filters={"planDigest": plan_digest},
            )
            if not logs:
                return None
            receipt = web3.eth.get_transaction_receipt(logs[-1]["transactionHash"])
        if receipt.status != 1:
            raise RuntimeError("TESTNET_TRANSACTION_REVERTED")
        events = contract.events.SettlementExecuted().process_receipt(receipt)
        matching = [item for item in events if item["args"]["planDigest"].hex().lower() == plan_digest[2:].lower()]
        if len(matching) != 1:
            raise RuntimeError("TESTNET_EVENT_RECONCILIATION_FAILED")
        event = matching[0]
        block = web3.eth.get_block(receipt.blockNumber)
        confirmations = web3.eth.block_number - receipt.blockNumber + 1
        args = dict(event["args"])
        serial = {key: ("0x" + value.hex() if isinstance(value, bytes) else value) for key, value in args.items()}
        # Balance deltas are emitted canonically so historical state is not
        # inferred from mutable latest balances.
        deltas = {
            "buyer_base": int(args["baseAmount"]),
            "seller_base": -int(args["baseAmount"]),
            "buyer_quote": -int(args["quoteAmount"]),
            "seller_quote": int(args["quoteAmount"]),
        }
        return ChainReceipt(
            tx_hash=web3.to_hex(receipt.transactionHash),
            block_number=receipt.blockNumber,
            block_timestamp=int(block.timestamp),
            confirmations=confirmations,
            event_log_index=event["logIndex"],
            event=serial,
            balance_deltas=deltas,
        )
