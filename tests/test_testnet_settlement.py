"""Local, network-free coverage for the Sepolia test-asset boundary."""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from sqlalchemy import func, select

from src.config import clear_settings_cache, load_settings
from src.layer2_cow.db import (
    ExecutionJobRow,
    OnchainSettlementJobRow,
    OnchainSettlementReceiptRow,
    close_db,
    get_session,
    init_db,
)
from src.layer2_cow.engine import BatchAuctionEngine
from src.layer2_cow.lifecycle import persist_batch_and_execution_jobs
from src.layer2_cow.models import Batch, Intent, OrderSide
from src.layer2_cow.netting import calculate_exact_netting
from src.testnet.adapter import ChainReceipt
from src.testnet.models import SettlementPlanV1, build_settlement_typed_data
from src.testnet.service import TestnetSettlementError, attach_signature, get_job
from src.testnet.worker import process_once


BUYER_KEY = "0x" + "11" * 32
SELLER_KEY = "0x" + "22" * 32
SUBMITTER_KEY = "0x" + "33" * 32
CONTRACT = "0x" + "44" * 20
BASE = "0x" + "55" * 20
QUOTE = "0x" + "66" * 20


@pytest.fixture(autouse=True)
def isolated_testnet(monkeypatch, tmp_path):
    asyncio.run(close_db())
    values = {
        "CIPHERMESH_PROFILE": "demo-testnet",
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'testnet.db').as_posix()}",
        "TESTNET_RPC_URL": "http://127.0.0.1:18545",
        "TESTNET_SETTLEMENT_CONTRACT": CONTRACT,
        "TESTNET_BASE_TOKEN_ADDRESS": BASE,
        "TESTNET_QUOTE_TOKEN_ADDRESS": QUOTE,
        "TESTNET_BUYER_ADDRESS": Account.from_key(BUYER_KEY).address,
        "TESTNET_SELLER_ADDRESS": Account.from_key(SELLER_KEY).address,
        "TESTNET_SUBMITTER_ADDRESS": Account.from_key(SUBMITTER_KEY).address,
        "TESTNET_CONFIRMATIONS": "2",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    clear_settings_cache()
    asyncio.run(init_db())
    yield
    asyncio.run(close_db())
    clear_settings_cache()


def _intents():
    common = dict(symbol="BTC/USDT", witness_hash="ab" * 32, timestamp=2_000_000_000_000)
    return [
        Intent(agent_id="buyer-agent", side=OrderSide.BUY, amount=100, limit_price=65_000, **common),
        Intent(agent_id="seller-agent", side=OrderSide.SELL, amount=80, limit_price=65_000, **common),
    ]


async def _create_job(now_ms: int = 2_000_000_000_000):
    intents = _intents()
    result = BatchAuctionEngine().run_batch(Batch(intents=intents))
    exact = calculate_exact_netting(intents)
    residual_ids = await persist_batch_and_execution_jobs(
        result, intents, now_ms=now_ms, exact_summary=exact, correlation_id="trace-testnet"
    )
    async with get_session() as session:
        job = (await session.execute(select(OnchainSettlementJobRow))).scalar_one()
    return result, exact, residual_ids, job.onchain_job_id


async def _sign(job_id: str):
    detail = await get_job(job_id)
    assert detail is not None
    plan = SettlementPlanV1.model_validate(detail["plan"])
    typed = build_settlement_typed_data(plan, chain_id=detail["chain_id"], verifying_contract=detail["contract_address"])
    buyer = "0x" + Account.sign_message(encode_typed_data(full_message=typed), BUYER_KEY).signature.hex()
    seller = "0x" + Account.sign_message(encode_typed_data(full_message=typed), SELLER_KEY).signature.hex()
    await attach_signature(job_id, "BUYER", buyer)
    await attach_signature(job_id, "SELLER", seller)
    return plan


class FakeAdapter:
    def __init__(self, *, delayed=False, bad_deltas=False):
        self.delayed = delayed
        self.bad_deltas = bad_deltas
        self.submits = 0
        self.lookups = 0
        self.tx_hash = "0x" + "77" * 32
        self.plan = None

    async def submit(self, plan, buyer_signature, seller_signature):
        assert buyer_signature and seller_signature
        self.submits += 1
        self.plan = plan
        return self.tx_hash

    async def find_receipt(self, plan_digest, tx_hash):
        self.lookups += 1
        if self.plan is None or (self.delayed and self.lookups < 3):
            return None
        deltas = {
            "buyer_base": self.plan.base_amount,
            "seller_base": -self.plan.base_amount,
            "buyer_quote": -self.plan.quote_amount,
            "seller_quote": self.plan.quote_amount,
        }
        if self.bad_deltas:
            deltas["buyer_base"] -= 1
        return ChainReceipt(
            tx_hash=self.tx_hash, block_number=123, block_timestamp=2_000_000_001,
            confirmations=2, event_log_index=0,
            event={"planDigest": plan_digest, "residualBaseAmount": self.plan.residual_base_amount},
            balance_deltas=deltas,
        )


def test_settlement_transaction_creates_internal_and_residual_outboxes():
    async def run():
        _, exact, residual_ids, job_id = await _create_job()
        assert exact.internal_matched_quantity == 80
        assert exact.external_execution_quantity == 20
        assert len(residual_ids) == 1
        async with get_session() as session:
            assert (await session.execute(select(func.count()).select_from(ExecutionJobRow))).scalar_one() == 1
            assert (await session.execute(select(func.count()).select_from(OnchainSettlementJobRow))).scalar_one() == 1
        detail = await get_job(job_id)
        assert detail["internal_onchain_status"] == "PENDING"
        assert detail["residual_live_routed"] is False
        assert detail["plan"]["baseAmount"] == 80 * 10**8
        assert detail["plan"]["residualBaseAmount"] == 20 * 10**8
    asyncio.run(run())


def test_signatures_are_role_bound_and_plan_mutation_is_rejected():
    async def run():
        _, _, _, job_id = await _create_job()
        detail = await get_job(job_id)
        plan = SettlementPlanV1.model_validate(detail["plan"])
        typed = build_settlement_typed_data(plan, chain_id=detail["chain_id"], verifying_contract=detail["contract_address"])
        wrong = "0x" + Account.sign_message(encode_typed_data(full_message=typed), SELLER_KEY).signature.hex()
        with pytest.raises(TestnetSettlementError, match="bound principal"):
            await attach_signature(job_id, "BUYER", wrong)
        mutated = plan.model_copy(update={"base_amount": plan.base_amount - 1})
        mutated_typed = build_settlement_typed_data(mutated, chain_id=detail["chain_id"], verifying_contract=detail["contract_address"])
        mutated_sig = "0x" + Account.sign_message(encode_typed_data(full_message=mutated_typed), BUYER_KEY).signature.hex()
        with pytest.raises(TestnetSettlementError, match="bound principal"):
            await attach_signature(job_id, "BUYER", mutated_sig)
    asyncio.run(run())


def test_worker_confirms_only_after_event_and_balance_reconciliation():
    async def run():
        _, _, _, job_id = await _create_job()
        await _sign(job_id)
        adapter = FakeAdapter()
        result = await process_once(adapter, load_settings(), job_id=job_id, now_ms=2_000_000_000_100)
        assert result["status"] == "CONFIRMED"
        assert adapter.submits == 1
        assert await process_once(adapter, load_settings(), job_id=job_id, now_ms=2_000_000_010_000) is None
        async with get_session() as session:
            assert (await session.execute(select(func.count()).select_from(OnchainSettlementReceiptRow))).scalar_one() == 1
    asyncio.run(run())


def test_submitted_unknown_is_reconciled_before_any_resend():
    async def run():
        _, _, _, job_id = await _create_job()
        await _sign(job_id)
        adapter = FakeAdapter(delayed=True)
        first = await process_once(adapter, load_settings(), job_id=job_id, now_ms=2_000_000_000_100)
        assert first["status"] == "SUBMITTED"
        second = await process_once(adapter, load_settings(), job_id=job_id, now_ms=2_000_000_006_000)
        assert second["status"] == "CONFIRMED"
        assert adapter.submits == 1
    asyncio.run(run())


def test_bad_reconciliation_fails_closed():
    async def run():
        _, _, _, job_id = await _create_job()
        await _sign(job_id)
        result = await process_once(FakeAdapter(bad_deltas=True), load_settings(), job_id=job_id, now_ms=2_000_000_000_100)
        assert result["status"] == "REVERTED"
        detail = await get_job(job_id)
        assert detail["internal_onchain_status"] == "REVERTED"
    asyncio.run(run())


def test_demo_testnet_config_is_fail_closed_and_secret_safe():
    config = load_settings()
    assert config.testnet_chain_id == 11155111
    assert config.public_summary()["testnet"]["rpc_configured"] is True
    rendered = json.dumps(config.public_summary())
    assert "127.0.0.1:18545" not in rendered
    environment = dict(**{key: value for key, value in {
        "TESTNET_SETTLEMENT_CONTRACT": CONTRACT,
        "TESTNET_BASE_TOKEN_ADDRESS": BASE,
    }.items()})
    with pytest.raises(ValueError, match="configuration is incomplete"):
        load_settings("demo-testnet", environ=environment)


def test_testnet_api_surface_has_no_private_key_schema():
    from src.layer2_cow.application import create_app

    app = create_app()
    paths = set(app.openapi()["paths"])
    assert {
        "/testnet/deployment", "/testnet/settlements/{settlement_id}",
        "/testnet/jobs/{job_id}", "/testnet/jobs/{job_id}/signatures",
        "/testnet/jobs/{job_id}/submit",
    }.issubset(paths)
    assert "private_key" not in json.dumps(app.openapi()).lower()


def test_expired_plan_rejects_signature_before_state_change():
    async def run():
        past = int((time.time() - 901) * 1000)
        _, _, _, job_id = await _create_job(now_ms=past)
        with pytest.raises(TestnetSettlementError, match="expired"):
            await attach_signature(job_id, "BUYER", "0x" + "00" * 65)
        detail = await get_job(job_id)
        assert detail["buyer_signature_attached"] is False
        assert detail["internal_onchain_status"] == "PENDING"
    asyncio.run(run())


def test_non_testnet_profile_never_creates_onchain_job(monkeypatch):
    async def run():
        monkeypatch.setenv("CIPHERMESH_PROFILE", "demo-offline")
        clear_settings_cache()
        intents = _intents()
        result = BatchAuctionEngine().run_batch(Batch(batch_id="offline-batch", intents=intents))
        await persist_batch_and_execution_jobs(
            result, intents, now_ms=2_000_000_000_000,
            exact_summary=calculate_exact_netting(intents), correlation_id="offline-trace",
        )
        async with get_session() as session:
            count = (await session.execute(select(func.count()).select_from(OnchainSettlementJobRow))).scalar_one()
        assert count == 0
    asyncio.run(run())
