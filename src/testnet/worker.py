"""Lease-based durable worker for the opt-in internal Sepolia DvP."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from sqlalchemy import or_, select

from ..config import Settings
from ..layer2_cow.db import (
    OnchainSettlementAttemptRow,
    OnchainSettlementJobRow,
    OnchainSettlementReceiptRow,
    get_session,
)
from .adapter import ChainReceipt, SepoliaAdapter
from .models import SettlementPlanV1


def _expected_deltas(plan: SettlementPlanV1) -> dict[str, int]:
    return {
        "buyer_base": plan.base_amount,
        "seller_base": -plan.base_amount,
        "buyer_quote": -plan.quote_amount,
        "seller_quote": plan.quote_amount,
    }


def reconcile(plan: SettlementPlanV1, digest: str, receipt: ChainReceipt, confirmations: int) -> None:
    event_digest = str(receipt.event.get("planDigest", "")).lower()
    if event_digest != digest.lower():
        raise RuntimeError("TESTNET_PLAN_DIGEST_MISMATCH")
    if receipt.confirmations < confirmations:
        raise RuntimeError("TESTNET_CONFIRMATIONS_PENDING")
    if receipt.balance_deltas != _expected_deltas(plan):
        raise RuntimeError("TESTNET_BALANCE_RECONCILIATION_FAILED")
    if int(receipt.event.get("residualBaseAmount", -1)) != plan.residual_base_amount:
        raise RuntimeError("TESTNET_RESIDUAL_RECONCILIATION_FAILED")


async def process_once(
    adapter: SepoliaAdapter,
    settings: Settings,
    *,
    worker_id: str = "testnet-worker",
    now_ms: int | None = None,
    job_id: str | None = None,
) -> dict[str, Any] | None:
    """Process at most one job; submitted/unknown work is reconciled first."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    async with get_session() as session:
        async with session.begin():
            predicates = [
                OnchainSettlementJobRow.status.in_(["PENDING", "RETRYABLE", "SUBMITTED", "LEASED"]),
                OnchainSettlementJobRow.next_attempt_at <= now,
                or_(OnchainSettlementJobRow.claim_expires_at.is_(None), OnchainSettlementJobRow.claim_expires_at <= now),
            ]
            if job_id is not None:
                predicates.append(OnchainSettlementJobRow.onchain_job_id == job_id)
            row = (
                await session.execute(
                    select(OnchainSettlementJobRow).where(*predicates).order_by(
                        OnchainSettlementJobRow.created_at
                    ).limit(1)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            if not row.buyer_signature or not row.seller_signature:
                return {"onchain_job_id": row.onchain_job_id, "status": "PENDING", "reason": "SIGNATURES_REQUIRED"}
            row.status = "LEASED"
            row.claimed_by = worker_id
            row.claim_expires_at = now + 30_000
            row.updated_at = now
            job_id = row.onchain_job_id
            digest = row.plan_digest
            tx_hash = row.tx_hash
            plan = SettlementPlanV1.model_validate(json.loads(row.plan_json))
            buyer_signature = row.buyer_signature
            seller_signature = row.seller_signature

    started = now
    outcome = "ERROR"
    error_code: str | None = None
    error_message: str | None = None
    retryable = False
    receipt: ChainReceipt | None = None
    try:
        # Always query by tx hash or canonical plan digest before submitting.
        receipt = await adapter.find_receipt(digest, tx_hash)
        if receipt is None and tx_hash is None:
            tx_hash = await adapter.submit(plan, buyer_signature, seller_signature)
        if receipt is None:
            receipt = await adapter.find_receipt(digest, tx_hash)
        if receipt is not None:
            try:
                reconcile(plan, digest, receipt, settings.testnet_confirmations)
            except RuntimeError as exc:
                if str(exc) == "TESTNET_CONFIRMATIONS_PENDING":
                    receipt = None
                else:
                    raise
        outcome = "SUBMITTED" if receipt is None else "CONFIRMED"
    except RuntimeError as exc:
        receipt = None
        error_code = str(exc).split(":", 1)[0]
        error_message = str(exc)[:500]
        retryable = error_code not in {
            "TESTNET_TRANSACTION_REVERTED", "TESTNET_PLAN_DIGEST_MISMATCH",
            "TESTNET_BALANCE_RECONCILIATION_FAILED", "TESTNET_RESIDUAL_RECONCILIATION_FAILED",
        }

    completed = int(time.time() * 1000) if now_ms is None else now + 1
    async with get_session() as session:
        async with session.begin():
            row = await session.get(OnchainSettlementJobRow, job_id)
            assert row is not None
            row.attempt_count += 1
            row.tx_hash = tx_hash
            row.claimed_by = None
            row.claim_expires_at = None
            row.updated_at = completed
            if receipt is not None:
                row.status = "CONFIRMED"
                row.submitted_at = row.submitted_at or started
                row.confirmed_at = completed
                session.add(OnchainSettlementReceiptRow(
                    receipt_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"ciphermesh:receipt:{receipt.tx_hash}")),
                    onchain_job_id=job_id,
                    tx_hash=receipt.tx_hash,
                    chain_id=settings.testnet_chain_id,
                    block_number=receipt.block_number,
                    block_timestamp=receipt.block_timestamp,
                    confirmations=receipt.confirmations,
                    event_log_index=receipt.event_log_index,
                    event_json=json.dumps(receipt.event, sort_keys=True, separators=(",", ":")),
                    balance_deltas_json=json.dumps(receipt.balance_deltas, sort_keys=True, separators=(",", ":")),
                    plan_digest=digest,
                    reconciled=True,
                    created_at=completed,
                ))
            elif tx_hash is not None and error_code is None:
                row.status = "SUBMITTED"
                row.submitted_at = row.submitted_at or started
                row.next_attempt_at = completed + 5_000
            else:
                row.last_error_code = error_code
                row.last_error_message = error_message
                if retryable and row.attempt_count < row.max_attempts:
                    row.status = "RETRYABLE"
                    row.next_attempt_at = completed + 5_000
                else:
                    row.status = "DEAD_LETTER" if retryable else "REVERTED"
            session.add(OnchainSettlementAttemptRow(
                attempt_id=str(uuid.uuid4()), onchain_job_id=job_id,
                attempt_number=row.attempt_count, started_at=started, completed_at=completed,
                outcome=row.status, retryable=retryable, tx_hash=tx_hash,
                error_code=error_code, error_message=error_message,
            ))
            final_status = row.status
    return {"onchain_job_id": job_id, "status": final_status, "tx_hash": tx_hash}
