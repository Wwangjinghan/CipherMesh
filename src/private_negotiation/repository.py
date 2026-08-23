"""Durable, public-only persistence for the private-negotiation protocol.

The table layout intentionally has no columns for private prices, budgets,
inventory, strategy parameters, chain-of-thought, or private keys.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import BigInteger, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from src.layer2_cow.db import Base, ExecutionJobRow

from .schemas import (
    AgreementArtifactV1,
    BoundedOfferV1,
    NegotiationProofEnvelopeV1,
    NegotiationSessionV1,
    NegotiationSettlementV1,
    ResidualActionRequestV1,
    ResidualPositionV1,
    SessionParticipantV1,
    TermsAcceptanceV1,
)


class NegotiationSessionRow(Base):
    __tablename__ = "negotiation_sessions"
    __table_args__ = (
        UniqueConstraint("environment", "session_nonce", name="uq_negotiation_session_nonce"),
    )

    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    environment: Mapped[str] = mapped_column(String, nullable=False)
    compatibility_tag: Mapped[str] = mapped_column(String, nullable=False, index=True)
    session_nonce: Mapped[str] = mapped_column(String, nullable=False)
    deadline: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, index=True)
    domain_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NegotiationParticipantRow(Base):
    __tablename__ = "negotiation_participants"
    __table_args__ = (
        UniqueConstraint("session_id", "participant_id", name="uq_negotiation_participant"),
        UniqueConstraint("session_id", "participant_nonce", name="uq_negotiation_participant_nonce"),
        UniqueConstraint("session_id", "role", name="uq_negotiation_participant_role"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    participant_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    principal_id: Mapped[str] = mapped_column(String, nullable=False)
    agent_id: Mapped[str] = mapped_column(String, nullable=False)
    agent_signer_address: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    mandate_commitment: Mapped[str] = mapped_column(String, nullable=False)
    compatibility_tag: Mapped[str] = mapped_column(String, nullable=False)
    participant_nonce: Mapped[str] = mapped_column(String, nullable=False)
    deadline: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NegotiationOfferRow(Base):
    __tablename__ = "negotiation_offers"
    __table_args__ = (
        UniqueConstraint("session_id", "offer_nonce", name="uq_negotiation_offer_nonce"),
        UniqueConstraint("session_id", "participant_id", name="uq_negotiation_offer_participant"),
    )

    offer_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    participant_id: Mapped[str] = mapped_column(String, nullable=False)
    offer_json: Mapped[str] = mapped_column(Text, nullable=False)
    offer_nonce: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NegotiationProofRow(Base):
    __tablename__ = "negotiation_proofs"
    __table_args__ = (
        UniqueConstraint("session_id", "proof_nonce", name="uq_negotiation_proof_nonce"),
        UniqueConstraint("session_id", "participant_id", "terms_digest", name="uq_negotiation_proof_scope"),
    )

    proof_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    participant_id: Mapped[str] = mapped_column(String, nullable=False)
    terms_digest: Mapped[str] = mapped_column(String, nullable=False, index=True)
    proof_digest: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    proof_nonce: Mapped[str] = mapped_column(String, nullable=False)
    envelope_json: Mapped[str] = mapped_column(Text, nullable=False)
    verified_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NegotiationAcceptanceRow(Base):
    __tablename__ = "negotiation_acceptances"
    __table_args__ = (
        UniqueConstraint("session_id", "agreement_nonce", name="uq_negotiation_agreement_nonce"),
        UniqueConstraint("session_id", "participant_id", "terms_digest", name="uq_negotiation_acceptance_scope"),
    )

    acceptance_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    participant_id: Mapped[str] = mapped_column(String, nullable=False)
    terms_digest: Mapped[str] = mapped_column(String, nullable=False, index=True)
    agreement_nonce: Mapped[str] = mapped_column(String, nullable=False)
    acceptance_json: Mapped[str] = mapped_column(Text, nullable=False)
    verified_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class AgreementArtifactRow(Base):
    __tablename__ = "agreement_artifacts"

    agreement_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    terms_digest: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    artifact_digest: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    terms_json: Mapped[str] = mapped_column(Text, nullable=False)
    artifact_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NegotiationSettlementRow(Base):
    __tablename__ = "negotiation_settlements"

    settlement_id: Mapped[str] = mapped_column(String, primary_key=True)
    agreement_id: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    settlement_json: Mapped[str] = mapped_column(Text, nullable=False)
    settled_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ResidualPositionRow(Base):
    __tablename__ = "residual_positions"

    residual_id: Mapped[str] = mapped_column(String, primary_key=True)
    agreement_id: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    owner_principal_id: Mapped[str] = mapped_column(String, nullable=False)
    owner_agent_id: Mapped[str] = mapped_column(String, nullable=False)
    residual_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ResidualActionRow(Base):
    __tablename__ = "residual_action_requests"
    __table_args__ = (
        UniqueConstraint("residual_id", "action_nonce", name="uq_residual_action_nonce"),
    )

    action_id: Mapped[str] = mapped_column(String, primary_key=True)
    residual_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    action_digest: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    action_nonce: Mapped[str] = mapped_column(String, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    execution_job_id: Mapped[str | None] = mapped_column(String, nullable=True, unique=True)
    next_session_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class NegotiationEventRow(Base):
    __tablename__ = "negotiation_events"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence", name="uq_negotiation_event_sequence"),
    )

    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


def dump_json(value: Any) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def load_json(value: str) -> Any:
    return json.loads(value)


class NegotiationRepository:
    """Small query boundary; state transitions remain in the service."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def session(self, session_id: str) -> NegotiationSessionRow | None:
        return await self.db.get(NegotiationSessionRow, session_id)

    async def agreement(self, agreement_id: str) -> AgreementArtifactRow | None:
        return await self.db.get(AgreementArtifactRow, agreement_id)

    async def residual(self, residual_id: str) -> ResidualPositionRow | None:
        return await self.db.get(ResidualPositionRow, residual_id)

    async def participants(self, session_id: str) -> list[NegotiationParticipantRow]:
        result = await self.db.execute(
            select(NegotiationParticipantRow)
            .where(NegotiationParticipantRow.session_id == session_id)
            .order_by(NegotiationParticipantRow.row_id)
        )
        return list(result.scalars())

    async def offers(self, session_id: str) -> list[NegotiationOfferRow]:
        result = await self.db.execute(
            select(NegotiationOfferRow)
            .where(NegotiationOfferRow.session_id == session_id)
            .order_by(NegotiationOfferRow.created_at)
        )
        return list(result.scalars())

    async def proofs(self, session_id: str) -> list[NegotiationProofRow]:
        result = await self.db.execute(
            select(NegotiationProofRow)
            .where(NegotiationProofRow.session_id == session_id)
            .order_by(NegotiationProofRow.verified_at)
        )
        return list(result.scalars())

    async def acceptances(self, session_id: str) -> list[NegotiationAcceptanceRow]:
        result = await self.db.execute(
            select(NegotiationAcceptanceRow)
            .where(NegotiationAcceptanceRow.session_id == session_id)
            .order_by(NegotiationAcceptanceRow.verified_at)
        )
        return list(result.scalars())

    async def settlement_for(self, agreement_id: str) -> NegotiationSettlementRow | None:
        result = await self.db.execute(
            select(NegotiationSettlementRow).where(
                NegotiationSettlementRow.agreement_id == agreement_id
            )
        )
        return result.scalar_one_or_none()

    async def residual_for(self, agreement_id: str) -> ResidualPositionRow | None:
        result = await self.db.execute(
            select(ResidualPositionRow).where(ResidualPositionRow.agreement_id == agreement_id)
        )
        return result.scalar_one_or_none()

    async def actions(self, residual_id: str) -> list[ResidualActionRow]:
        result = await self.db.execute(
            select(ResidualActionRow)
            .where(ResidualActionRow.residual_id == residual_id)
            .order_by(ResidualActionRow.created_at)
        )
        return list(result.scalars())

    async def action(self, action_id: str) -> ResidualActionRow | None:
        return await self.db.get(ResidualActionRow, action_id)

    async def execution_jobs(self, residual_id: str) -> list[ExecutionJobRow]:
        actions = await self.actions(residual_id)
        ids = [row.execution_job_id for row in actions if row.execution_job_id]
        if not ids:
            return []
        result = await self.db.execute(
            select(ExecutionJobRow).where(ExecutionJobRow.execution_job_id.in_(ids))
        )
        return list(result.scalars())

    async def events(self, session_id: str) -> list[NegotiationEventRow]:
        result = await self.db.execute(
            select(NegotiationEventRow)
            .where(NegotiationEventRow.session_id == session_id)
            .order_by(NegotiationEventRow.sequence)
        )
        return list(result.scalars())


def session_model(row: NegotiationSessionRow) -> NegotiationSessionV1:
    return NegotiationSessionV1(
        session_id=row.session_id,
        environment=row.environment,
        compatibility_tag=row.compatibility_tag,
        session_nonce=row.session_nonce,
        deadline=row.deadline,
        status=row.status,
        domain=load_json(row.domain_json),
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def participant_model(row: NegotiationParticipantRow) -> SessionParticipantV1:
    return SessionParticipantV1(
        participant_id=row.participant_id,
        session_id=row.session_id,
        principal_id=row.principal_id,
        agent_id=row.agent_id,
        agent_signer_address=row.agent_signer_address,
        role=row.role,
        mandate_commitment=row.mandate_commitment,
        compatibility_tag=row.compatibility_tag,
        participant_nonce=row.participant_nonce,
        deadline=row.deadline,
        status=row.status,
        created_at=row.created_at,
    )


def offer_model(row: NegotiationOfferRow) -> BoundedOfferV1:
    return BoundedOfferV1.model_validate(load_json(row.offer_json))


def proof_model(row: NegotiationProofRow) -> NegotiationProofEnvelopeV1:
    return NegotiationProofEnvelopeV1.model_validate(load_json(row.envelope_json))


def acceptance_model(row: NegotiationAcceptanceRow) -> TermsAcceptanceV1:
    return TermsAcceptanceV1.model_validate(load_json(row.acceptance_json))


def agreement_model(row: AgreementArtifactRow) -> AgreementArtifactV1:
    return AgreementArtifactV1.model_validate(load_json(row.artifact_json))


def settlement_model(row: NegotiationSettlementRow) -> NegotiationSettlementV1:
    return NegotiationSettlementV1.model_validate(load_json(row.settlement_json))


def residual_model(row: ResidualPositionRow) -> ResidualPositionV1:
    return ResidualPositionV1.model_validate(load_json(row.residual_json))


def action_model(row: ResidualActionRow) -> ResidualActionRequestV1:
    return ResidualActionRequestV1.model_validate(load_json(row.request_json))
