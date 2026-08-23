"""HTTP surface for public private-negotiation protocol artifacts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.layer2_cow.db import get_session
from src.config import load_settings
from src.agent_protocol.errors import ProtocolError
from src.recording import RECORDING_PROFILE, current_generation_id

from .domain import NegotiationError
from .fixtures import create_demo, demo_fixture_id
from .schemas import (
    AddParticipantRequest,
    CommitTermsRequest,
    CreateDemoRequest,
    CreateResidualActionRequest,
    CreateSessionRequest,
    FinalizeAgreementRequest,
    SettleAgreementRequest,
    SubmitOfferRequest,
    SubmitProofRequest,
)
from .service import PrivateNegotiationService


router = APIRouter(tags=["private-negotiation"])


async def database_session():
    async with get_session() as db:
        yield db


def service(db: AsyncSession = Depends(database_session)) -> PrivateNegotiationService:
    return PrivateNegotiationService(db)


def _raise(exc: NegotiationError):
    raise HTTPException(
        status_code=exc.status_code,
        detail={"error_code": exc.code, "message": exc.message},
    ) from exc


@router.post("/api/negotiations/demo")
async def demo(
    request: CreateDemoRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        settings = load_settings()
        generation_id = (
            await current_generation_id()
            if settings.profile == RECORDING_PROFILE else None
        )
        return await create_demo(
            protocol,
            fixture_id=demo_fixture_id(
                request.deterministic_seed,
                generation_id=generation_id,
            ),
        )
    except NegotiationError as exc:
        _raise(exc)
    except ProtocolError as exc:
        raise HTTPException(
            status_code=409,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc


@router.post("/api/negotiations/sessions")
async def create_session(
    request: CreateSessionRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.create_session(request)
    except NegotiationError as exc:
        _raise(exc)


@router.get("/api/negotiations/sessions/{session_id}")
async def get_session_view(
    session_id: str,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.get_session(session_id)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/negotiations/sessions/{session_id}/participants")
async def add_participant(
    session_id: str,
    request: AddParticipantRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.add_participant(session_id, request)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/negotiations/sessions/{session_id}/offers")
async def submit_offer(
    session_id: str,
    request: SubmitOfferRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.submit_offer(session_id, request)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/negotiations/sessions/{session_id}/proofs")
async def submit_proof(
    session_id: str,
    request: SubmitProofRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.submit_proof(session_id, request)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/negotiations/sessions/{session_id}/commit")
async def commit_terms(
    session_id: str,
    request: CommitTermsRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.commit_terms(session_id, request)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/negotiations/sessions/{session_id}/finalize")
async def finalize(
    session_id: str,
    request: FinalizeAgreementRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.finalize(session_id, request)
    except NegotiationError as exc:
        _raise(exc)


@router.get("/api/agreements/{agreement_id}")
async def get_agreement(
    agreement_id: str,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.get_agreement(agreement_id)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/agreements/{agreement_id}/settle")
async def settle_agreement(
    agreement_id: str,
    request: SettleAgreementRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.settle(agreement_id, request)
    except NegotiationError as exc:
        _raise(exc)


@router.get("/api/residuals/{residual_id}")
async def get_residual(
    residual_id: str,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        return await protocol.get_residual(residual_id)
    except NegotiationError as exc:
        _raise(exc)


@router.post("/api/residuals/{residual_id}/actions")
async def act_on_residual(
    residual_id: str,
    request: CreateResidualActionRequest,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        action, job_id = await protocol.act_on_residual(residual_id, request)
        return {"action": action, "execution_job_id": job_id}
    except NegotiationError as exc:
        _raise(exc)


@router.get("/api/residuals/{residual_id}/actions/{action_id}")
async def get_residual_action(
    residual_id: str,
    action_id: str,
    protocol: PrivateNegotiationService = Depends(service),
):
    try:
        result = await protocol.get_action(action_id)
        if result["action"].residual_id != residual_id:
            raise NegotiationError("CROSS_RESIDUAL_ARTIFACT", "action belongs to another residual")
        return result
    except NegotiationError as exc:
        _raise(exc)
