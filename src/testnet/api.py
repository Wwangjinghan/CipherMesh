"""HTTP surface for public testnet-plan facts and durable status."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..config import load_settings
from ..layer2_cow.db import init_db
from .adapter import Web3SepoliaAdapter
from .models import SignatureAttachment
from .service import (
    TestnetSettlementError,
    attach_signature,
    get_job,
    get_job_for_settlement,
)
from .worker import process_once


router = APIRouter(prefix="/testnet", tags=["testnet-settlement"])


def _http_error(exc: TestnetSettlementError) -> HTTPException:
    status = 404 if exc.code == "ONCHAIN_JOB_NOT_FOUND" else 409
    return HTTPException(status_code=status, detail={"error_code": exc.code, "message": str(exc)})


@router.get("/deployment")
async def deployment_metadata():
    settings = load_settings()
    deployment_path = Path("deployments") / f"{settings.testnet_chain_id}.json"
    if deployment_path.exists():
        return json.loads(deployment_path.read_text(encoding="utf-8"))
    return {
        "status": "TESTNET_DEPLOYMENT_BLOCKED",
        "chain_id": settings.testnet_chain_id,
        "network": "Ethereum Sepolia",
        "test_assets_only": True,
        "evidence_available": False,
    }


@router.get("/settlements/{settlement_id}")
async def settlement_testnet_status(settlement_id: str):
    await init_db()
    detail = await get_job_for_settlement(settlement_id)
    if detail is None:
        raise HTTPException(status_code=404, detail={
            "error_code": "ONCHAIN_JOB_NOT_FOUND", "message": "testnet settlement job not found"
        })
    return detail


@router.get("/jobs/{job_id}")
async def testnet_job(job_id: str):
    await init_db()
    detail = await get_job(job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail={
            "error_code": "ONCHAIN_JOB_NOT_FOUND", "message": "testnet settlement job not found"
        })
    return detail


@router.post("/jobs/{job_id}/signatures")
async def add_testnet_signature(job_id: str, body: SignatureAttachment):
    await init_db()
    try:
        return await attach_signature(job_id, body.role, body.signature)
    except TestnetSettlementError as exc:
        raise _http_error(exc) from exc


@router.post("/jobs/{job_id}/submit")
async def submit_testnet_job(job_id: str):
    """Wake the worker for an explicitly selected durable job."""
    await init_db()
    existing = await get_job(job_id)
    if existing is None:
        raise HTTPException(status_code=404, detail={
            "error_code": "ONCHAIN_JOB_NOT_FOUND", "message": "testnet settlement job not found"
        })
    settings = load_settings()
    if not settings.testnet_settlement_enabled:
        raise HTTPException(status_code=409, detail={
            "error_code": "TESTNET_PROFILE_REQUIRED", "message": "demo-testnet profile is required"
        })
    try:
        result = await process_once(Web3SepoliaAdapter(settings), settings, job_id=job_id)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail={
            "error_code": "TESTNET_SUBMISSION_UNAVAILABLE", "message": str(exc)
        }) from exc
    if result is None:
        raise HTTPException(status_code=409, detail={
            "error_code": "TESTNET_JOB_NOT_READY", "message": "job is not ready for submission"
        })
    return result
