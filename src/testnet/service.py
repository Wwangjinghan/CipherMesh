"""Persistence and authorization services for durable Sepolia jobs."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from decimal import Decimal
from typing import Any, Iterable

from eth_utils import to_checksum_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings, load_settings
from ..crypto_governance.signatures import recover_approval_signer
from ..layer2_cow.db import (
    OnchainSettlementAttemptRow,
    OnchainSettlementJobRow,
    OnchainSettlementReceiptRow,
    get_session,
)
from ..layer2_cow.engine import BatchResult
from ..layer2_cow.models import Intent
from ..layer2_cow.netting import ExactNettingSummary
from .models import (
    MECHANISM_VERSION,
    SettlementPlanV1,
    build_settlement_typed_data,
    canonical_json,
    text_bytes32,
    typed_data_digest,
)


class TestnetSettlementError(RuntimeError):
    __test__ = False

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _units(value: Decimal, decimals: int) -> int:
    scaled = value * (Decimal(10) ** decimals)
    if scaled != scaled.to_integral_value():
        raise TestnetSettlementError("TOKEN_PRECISION_EXCEEDED", "amount exceeds token precision")
    return int(scaled)


def _nonce(settlement_id: str, role: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{settlement_id}:{role}".encode()).digest(), "big")


def build_plan(
    result: BatchResult,
    exact: ExactNettingSummary,
    settings: Settings,
    *,
    now_seconds: int | None = None,
) -> SettlementPlanV1:
    now = int(time.time()) if now_seconds is None else now_seconds
    coordination = {
        "settlement_id": result.batch_id,
        "matched_volume": str(exact.internal_matched_quantity),
        "clearing_price": str(exact.clearing_price),
        "residual": str(exact.external_execution_quantity),
        "net_side": exact.net_side,
    }
    coordination_digest = "0x" + hashlib.sha256(
        canonical_json(coordination).encode("utf-8")
    ).hexdigest()
    return SettlementPlanV1(
        settlementId=text_bytes32(result.batch_id),
        coordinationDigest=coordination_digest,
        buyer=settings.testnet_buyer_address,
        seller=settings.testnet_seller_address,
        baseToken=settings.testnet_base_token_address,
        quoteToken=settings.testnet_quote_token_address,
        baseAmount=_units(exact.internal_matched_quantity, 8),
        quoteAmount=_units(exact.internal_matched_quantity * exact.clearing_price, 6),
        residualBaseAmount=_units(exact.external_execution_quantity, 8),
        deadline=now + 900,
        buyerNonce=_nonce(result.batch_id, "buyer"),
        sellerNonce=_nonce(result.batch_id, "seller"),
        mechanismVersion=text_bytes32(MECHANISM_VERSION),
    )


def add_onchain_job_to_session(
    session: AsyncSession,
    result: BatchResult,
    intents: Iterable[Intent],
    exact: ExactNettingSummary | None,
    *,
    trace_id: str,
    now_ms: int,
    settings: Settings | None = None,
) -> str | None:
    """Add the internal DvP outbox to the caller's settlement transaction."""
    config = settings or load_settings()
    if not config.testnet_settlement_enabled or exact is None:
        return None
    if exact.internal_matched_quantity <= 0:
        return None
    plan = build_plan(result, exact, config, now_seconds=now_ms // 1000)
    typed = build_settlement_typed_data(
        plan, chain_id=config.testnet_chain_id,
        verifying_contract=config.testnet_settlement_contract,
    )
    digest = typed_data_digest(typed)
    job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, (
        f"ciphermesh:onchain:{config.testnet_chain_id}:"
        f"{config.testnet_settlement_contract.lower()}:{result.batch_id}:{digest}"
    )))
    session.add(OnchainSettlementJobRow(
        onchain_job_id=job_id,
        settlement_id=result.batch_id,
        trace_id=trace_id,
        chain_id=config.testnet_chain_id,
        network=config.testnet_network,
        contract_address=to_checksum_address(config.testnet_settlement_contract),
        plan_digest=digest,
        plan_json=canonical_json(plan.message()),
        buyer_address=plan.buyer,
        seller_address=plan.seller,
        status="PENDING",
        attempt_count=0,
        max_attempts=3,
        next_attempt_at=now_ms,
        created_at=now_ms,
        updated_at=now_ms,
        version=0,
    ))
    return job_id


def _job_dict(row: OnchainSettlementJobRow, receipt: OnchainSettlementReceiptRow | None = None) -> dict[str, Any]:
    plan = json.loads(row.plan_json)
    return {
        "onchain_job_id": row.onchain_job_id,
        "settlement_id": row.settlement_id,
        "coordination_status": "SETTLED",
        "internal_onchain_status": row.status,
        "residual_execution_status": "MOCK_EXECUTED_OR_PENDING",
        "network": row.network,
        "chain_id": row.chain_id,
        "contract_address": row.contract_address,
        "plan_digest": row.plan_digest,
        "plan": plan,
        "buyer_signature_attached": bool(row.buyer_signature),
        "seller_signature_attached": bool(row.seller_signature),
        "tx_hash": row.tx_hash,
        "receipt": None if receipt is None else {
            "block_number": receipt.block_number,
            "block_timestamp": receipt.block_timestamp,
            "confirmations": receipt.confirmations,
            "event_log_index": receipt.event_log_index,
            "event": json.loads(receipt.event_json),
            "balance_deltas": json.loads(receipt.balance_deltas_json),
            "reconciled": receipt.reconciled,
        },
        "test_assets_only": True,
        "residual_live_routed": False,
    }


async def get_job(job_id: str) -> dict[str, Any] | None:
    async with get_session() as session:
        row = await session.get(OnchainSettlementJobRow, job_id)
        if row is None:
            return None
        receipt = (
            await session.execute(select(OnchainSettlementReceiptRow).where(
                OnchainSettlementReceiptRow.onchain_job_id == job_id
            ))
        ).scalar_one_or_none()
        return _job_dict(row, receipt)


async def get_job_for_settlement(settlement_id: str) -> dict[str, Any] | None:
    async with get_session() as session:
        row = (
            await session.execute(select(OnchainSettlementJobRow).where(
                OnchainSettlementJobRow.settlement_id == settlement_id
            ))
        ).scalar_one_or_none()
        if row is None:
            return None
        receipt = (
            await session.execute(select(OnchainSettlementReceiptRow).where(
                OnchainSettlementReceiptRow.onchain_job_id == row.onchain_job_id
            ))
        ).scalar_one_or_none()
        return _job_dict(row, receipt)


async def attach_signature(job_id: str, role: str, signature: str) -> dict[str, Any]:
    async with get_session() as session:
        async with session.begin():
            row = await session.get(OnchainSettlementJobRow, job_id)
            if row is None:
                raise TestnetSettlementError("ONCHAIN_JOB_NOT_FOUND", "on-chain job not found")
            if row.status not in {"PENDING", "RETRYABLE"}:
                raise TestnetSettlementError("ONCHAIN_JOB_IMMUTABLE", "job no longer accepts signatures")
            plan = SettlementPlanV1.model_validate(json.loads(row.plan_json))
            if int(time.time()) >= plan.deadline:
                raise TestnetSettlementError("SETTLEMENT_PLAN_EXPIRED", "settlement plan expired")
            typed = build_settlement_typed_data(plan, chain_id=row.chain_id, verifying_contract=row.contract_address)
            recovered = recover_approval_signer(typed, signature)
            role = role.upper()
            expected = row.buyer_address if role == "BUYER" else row.seller_address if role == "SELLER" else None
            if expected is None:
                raise TestnetSettlementError("INVALID_SETTLEMENT_ROLE", "role must be BUYER or SELLER")
            if recovered.lower() != expected.lower():
                raise TestnetSettlementError("SETTLEMENT_SIGNER_MISMATCH", "signature does not match the bound principal")
            if role == "BUYER":
                row.buyer_signature = signature
            else:
                row.seller_signature = signature
            row.updated_at = int(time.time() * 1000)
            row.version += 1
    detail = await get_job(job_id)
    assert detail is not None
    return detail
