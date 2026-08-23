"""Authoritative state machine for bilateral private-negotiation artifacts."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.layer2_cow.db import ExecutionJobRow

from .agreements import artifact_digest, terms_digest, verify_acceptance, verify_artifact
from .canonical import digest_object
from .domain import (
    FillPolicy,
    NegotiationError,
    ParticipantRole,
    ResidualAction,
    ResidualStatus,
    SessionStatus,
)
from .offers import bounded_offer_digest, validate_joint_terms, validate_offer
from .proofs import FixtureNegotiationProofProvider, NegotiationProofProvider
from .repository import (
    AgreementArtifactRow,
    NegotiationAcceptanceRow,
    NegotiationEventRow,
    NegotiationOfferRow,
    NegotiationParticipantRow,
    NegotiationProofRow,
    NegotiationRepository,
    NegotiationSessionRow,
    NegotiationSettlementRow,
    ResidualActionRow,
    ResidualPositionRow,
    acceptance_model,
    action_model,
    agreement_model,
    dump_json,
    load_json,
    offer_model,
    participant_model,
    proof_model,
    residual_model,
    session_model,
    settlement_model,
)
from .residuals import build_action
from .schemas import (
    AddParticipantRequest,
    AgreementArtifactV1,
    AgreementTermsV1,
    BoundedOfferV1,
    CommitTermsRequest,
    CreateResidualActionRequest,
    CreateSessionRequest,
    FinalizeAgreementRequest,
    NegotiationDomainV1,
    NegotiationSessionV1,
    NegotiationSettlementV1,
    PrivateNegotiationViewV1,
    ResidualActionRequestV1,
    ResidualPositionV1,
    SessionParticipantV1,
    SettleAgreementRequest,
    SubmitOfferRequest,
    SubmitProofRequest,
)
from .sessions import require_active_session, validate_participant_scope


def _now_ms() -> int:
    return int(time.time() * 1000)


def _uuid(kind: str, value: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ciphermesh:{kind}:{value}"))


class PrivateNegotiationService:
    """Fail-closed service over CipherMesh-visible protocol state only."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        proof_provider: NegotiationProofProvider | None = None,
        clock: Callable[[], int] = _now_ms,
    ):
        self.db = db
        self.repo = NegotiationRepository(db)
        self.proof_provider = proof_provider or FixtureNegotiationProofProvider()
        self.clock = clock

    async def _event(self, session_id: str, event_type: str, payload: dict) -> None:
        rows = await self.repo.events(session_id)
        sequence = len(rows) + 1
        self.db.add(
            NegotiationEventRow(
                event_id=_uuid("negotiation-event", f"{session_id}:{sequence}"),
                session_id=session_id,
                sequence=sequence,
                event_type=event_type,
                payload_json=dump_json(payload),
                created_at=self.clock(),
            )
        )

    @staticmethod
    def _require_row(row, code: str, message: str):
        if row is None:
            raise NegotiationError(code, message, status_code=404)
        return row

    async def create_session(self, request: CreateSessionRequest) -> NegotiationSessionV1:
        now = self.clock()
        if now >= request.deadline:
            raise NegotiationError("NEGOTIATION_SESSION_EXPIRED", "session deadline has passed")
        existing_result = await self.db.execute(
            select(NegotiationSessionRow).where(
                NegotiationSessionRow.environment == request.environment,
                NegotiationSessionRow.session_nonce == request.session_nonce,
            )
        )
        existing = existing_result.scalar_one_or_none()
        domain = NegotiationDomainV1(
            environment=request.environment,
            chain_id=request.chain_id,
            verifying_contract=request.verifying_contract,
        )
        identity = digest_object("SESSION_ID", request)
        session_id = _uuid("negotiation-session", identity)
        if existing:
            model = session_model(existing)
            if model.session_id != session_id or model.domain != domain:
                raise NegotiationError("SESSION_NONCE_REPLAY", "session nonce was used by another request")
            return model
        row = NegotiationSessionRow(
            session_id=session_id,
            environment=request.environment,
            compatibility_tag=request.compatibility_tag,
            session_nonce=request.session_nonce,
            deadline=request.deadline,
            status=SessionStatus.OPEN.value,
            domain_json=dump_json(domain),
            version=0,
            created_at=now,
            updated_at=now,
        )
        self.db.add(row)
        await self._event(session_id, "NEGOTIATION_SESSION_OPENED", {
            "compatibility_tag": request.compatibility_tag,
            "deadline": request.deadline,
        })
        await self.db.commit()
        return session_model(row)

    async def add_participant(
        self, session_id: str, request: AddParticipantRequest
    ) -> SessionParticipantV1:
        session_row = self._require_row(
            await self.repo.session(session_id), "NEGOTIATION_SESSION_NOT_FOUND", "session was not found"
        )
        session = session_model(session_row)
        require_active_session(session, now_ms=self.clock())
        if request.compatibility_tag != session.compatibility_tag:
            raise NegotiationError("COMPATIBILITY_TAG_MISMATCH", "participant tag differs")
        if self.clock() >= request.deadline:
            raise NegotiationError("PARTICIPANT_AUTHORITY_EXPIRED", "participant authority expired")
        result = await self.db.execute(
            select(NegotiationParticipantRow).where(
                NegotiationParticipantRow.session_id == session_id,
                NegotiationParticipantRow.participant_id == request.participant_id,
            )
        )
        existing = result.scalar_one_or_none()
        proposed = SessionParticipantV1(
            **request.model_dump(mode="python"),
            session_id=session_id,
            created_at=self.clock(),
        )
        if existing:
            current = participant_model(existing)
            if current.model_dump(exclude={"created_at"}) != proposed.model_dump(exclude={"created_at"}):
                raise NegotiationError("PARTICIPANT_REPLAY_CONFLICT", "participant payload changed")
            return current
        row = NegotiationParticipantRow(
            **{
                key: value.value if hasattr(value, "value") else value
                for key, value in proposed.model_dump(mode="python").items()
                if key not in {"schema_version"}
            }
        )
        self.db.add(row)
        session_row.status = SessionStatus.PROPOSING.value
        session_row.version += 1
        session_row.updated_at = self.clock()
        await self._event(session_id, "PARTICIPANT_JOINED", {
            "participant_id": proposed.participant_id,
            "principal_id": proposed.principal_id,
            "agent_id": proposed.agent_id,
            "role": proposed.role.value,
            "mandate_commitment": proposed.mandate_commitment,
        })
        await self.db.commit()
        return proposed

    async def submit_offer(self, session_id: str, request: SubmitOfferRequest):
        session_row = self._require_row(
            await self.repo.session(session_id), "NEGOTIATION_SESSION_NOT_FOUND", "session was not found"
        )
        result = await self.db.execute(
            select(NegotiationParticipantRow).where(
                NegotiationParticipantRow.session_id == session_id,
                NegotiationParticipantRow.participant_id == request.participant_id,
            )
        )
        participant_row = self._require_row(
            result.scalar_one_or_none(), "PARTICIPANT_NOT_FOUND", "participant was not found"
        )
        participant = participant_model(participant_row)
        validate_participant_scope(session_model(session_row), participant, now_ms=self.clock())
        offer = BoundedOfferV1(
            **request.model_dump(mode="python"), session_id=session_id, created_at=self.clock()
        )
        validate_offer(
            offer,
            participant,
            session_id=session_id,
            compatibility_tag=session_row.compatibility_tag,
            now_ms=self.clock(),
        )
        existing = await self.db.get(NegotiationOfferRow, offer.offer_id)
        if existing:
            current = offer_model(existing)
            if bounded_offer_digest(current) != bounded_offer_digest(offer):
                raise NegotiationError("OFFER_REPLAY_CONFLICT", "offer ID was reused")
            return current
        nonce_result = await self.db.execute(
            select(NegotiationOfferRow).where(
                NegotiationOfferRow.session_id == session_id,
                NegotiationOfferRow.offer_nonce == offer.offer_nonce,
            )
        )
        if nonce_result.scalar_one_or_none() is not None:
            raise NegotiationError(
                "OFFER_NONCE_REPLAY", "offer nonce was reused with another offer"
            )
        row = NegotiationOfferRow(
            offer_id=offer.offer_id,
            session_id=session_id,
            participant_id=offer.participant_id,
            offer_json=dump_json(offer),
            offer_nonce=offer.offer_nonce,
            created_at=offer.created_at,
        )
        self.db.add(row)
        await self._event(session_id, "BOUNDED_OFFER_PROPOSED", {
            "offer_id": offer.offer_id,
            "participant_id": offer.participant_id,
            "offer_digest": bounded_offer_digest(offer),
        })
        await self.db.commit()
        return offer

    async def submit_proof(self, session_id: str, request: SubmitProofRequest):
        envelope = request.envelope
        if envelope.session_id != session_id:
            raise NegotiationError("CROSS_SESSION_ARTIFACT", "proof belongs to another session")
        session_row = self._require_row(
            await self.repo.session(session_id), "NEGOTIATION_SESSION_NOT_FOUND", "session was not found"
        )
        require_active_session(session_model(session_row), now_ms=self.clock())
        result = await self.db.execute(
            select(NegotiationParticipantRow).where(
                NegotiationParticipantRow.session_id == session_id,
                NegotiationParticipantRow.participant_id == envelope.participant_id,
            )
        )
        participant = participant_model(self._require_row(
            result.scalar_one_or_none(), "PARTICIPANT_NOT_FOUND", "participant was not found"
        ))
        offer = await self.db.get(NegotiationOfferRow, envelope.offer_id)
        if offer is None or offer.session_id != session_id or offer.participant_id != participant.participant_id:
            raise NegotiationError("PROOF_OFFER_MISMATCH", "proof is not bound to this offer")
        verified = self.proof_provider.verify(
            envelope,
            participant=participant,
            expected_terms_digest=envelope.terms_digest,
            now_ms=self.clock(),
        )
        existing = await self.db.get(NegotiationProofRow, envelope.proof_id)
        if existing:
            current = proof_model(existing)
            if current != verified:
                raise NegotiationError("PROOF_REPLAY_CONFLICT", "proof ID was reused")
            return current
        self.db.add(NegotiationProofRow(
            proof_id=envelope.proof_id,
            session_id=session_id,
            participant_id=envelope.participant_id,
            terms_digest=envelope.terms_digest,
            proof_digest=envelope.proof_digest,
            proof_nonce=envelope.proof_nonce,
            envelope_json=dump_json(verified),
            verified_at=self.clock(),
        ))
        await self._event(session_id, "NEGOTIATION_PROOF_VERIFIED", {
            "participant_id": envelope.participant_id,
            "proof_digest": envelope.proof_digest,
            "proof_mode": envelope.proof_mode,
            "zk_status": envelope.zk_status,
            "real_zk_negotiation": False,
        })
        await self.db.commit()
        return verified

    async def commit_terms(self, session_id: str, request: CommitTermsRequest):
        acceptance = request.acceptance
        if acceptance.session_id != session_id:
            raise NegotiationError("CROSS_SESSION_ARTIFACT", "acceptance belongs to another session")
        session_row = self._require_row(
            await self.repo.session(session_id), "NEGOTIATION_SESSION_NOT_FOUND", "session was not found"
        )
        session = session_model(session_row)
        require_active_session(session, now_ms=self.clock())
        result = await self.db.execute(
            select(NegotiationParticipantRow).where(
                NegotiationParticipantRow.session_id == session_id,
                NegotiationParticipantRow.participant_id == acceptance.participant_id,
            )
        )
        participant = participant_model(self._require_row(
            result.scalar_one_or_none(), "PARTICIPANT_NOT_FOUND", "participant was not found"
        ))
        proof_result = await self.db.execute(
            select(NegotiationProofRow).where(
                NegotiationProofRow.session_id == session_id,
                NegotiationProofRow.participant_id == acceptance.participant_id,
                NegotiationProofRow.terms_digest == acceptance.terms_digest,
            )
        )
        if proof_result.scalar_one_or_none() is None:
            raise NegotiationError("NEGOTIATION_PROOF_REQUIRED", "verified proof is required before commit")
        verify_acceptance(
            acceptance,
            participant,
            session.domain,
            expected_terms_digest=acceptance.terms_digest,
            now_ms=self.clock(),
        )
        existing_result = await self.db.execute(
            select(NegotiationAcceptanceRow).where(
                NegotiationAcceptanceRow.session_id == session_id,
                NegotiationAcceptanceRow.participant_id == acceptance.participant_id,
                NegotiationAcceptanceRow.terms_digest == acceptance.terms_digest,
            )
        )
        existing = existing_result.scalar_one_or_none()
        if existing:
            current = acceptance_model(existing)
            if current != acceptance:
                raise NegotiationError("AGREEMENT_NONCE_REPLAY", "acceptance changed on replay")
            return current
        self.db.add(NegotiationAcceptanceRow(
            acceptance_id=_uuid("terms-acceptance", f"{session_id}:{acceptance.participant_id}:{acceptance.terms_digest}"),
            session_id=session_id,
            participant_id=acceptance.participant_id,
            terms_digest=acceptance.terms_digest,
            agreement_nonce=acceptance.agreement_nonce,
            acceptance_json=dump_json(acceptance),
            verified_at=self.clock(),
        ))
        participant_result = await self.db.execute(
            select(NegotiationParticipantRow).where(
                NegotiationParticipantRow.session_id == session_id,
                NegotiationParticipantRow.participant_id == acceptance.participant_id,
            )
        )
        participant_result.scalar_one().status = "COMMITTED"
        session_row.status = SessionStatus.COMMITTED.value
        session_row.version += 1
        session_row.updated_at = self.clock()
        await self._event(session_id, "TERMS_DIGEST_COMMITTED", {
            "participant_id": acceptance.participant_id,
            "terms_digest": acceptance.terms_digest,
        })
        await self.db.commit()
        return acceptance

    async def finalize(self, session_id: str, request: FinalizeAgreementRequest):
        session_row = self._require_row(
            await self.repo.session(session_id), "NEGOTIATION_SESSION_NOT_FOUND", "session was not found"
        )
        session = session_model(session_row)
        if request.terms.session_id != session_id or request.terms.environment != session.environment:
            raise NegotiationError("CROSS_SESSION_ARTIFACT", "terms belong to another session or environment")
        existing_result = await self.db.execute(
            select(AgreementArtifactRow).where(AgreementArtifactRow.session_id == session_id)
        )
        existing = existing_result.scalar_one_or_none()
        expected_terms_digest = terms_digest(request.terms)
        if existing:
            if load_json(existing.terms_json) != request.terms.model_dump(mode="json"):
                raise NegotiationError("DIFFERENT_TERMS_FINALIZATION", "session already finalized different terms")
            return agreement_model(existing)
        require_active_session(session, now_ms=self.clock())
        participants = [participant_model(row) for row in await self.repo.participants(session_id)]
        if len(participants) != 2:
            raise NegotiationError("NEGOTIATION_PARTICIPANTS_INCOMPLETE", "exactly two participants are required")
        by_role = {item.role: item for item in participants}
        if set(by_role) != {ParticipantRole.BUYER, ParticipantRole.SELLER}:
            raise NegotiationError("PARTICIPANT_ROLE_MISMATCH", "one buyer and one seller are required")
        offers = [offer_model(row) for row in await self.repo.offers(session_id)]
        offer_by_participant = {item.participant_id: item for item in offers}
        buyer, seller = by_role[ParticipantRole.BUYER], by_role[ParticipantRole.SELLER]
        if buyer.participant_id not in offer_by_participant or seller.participant_id not in offer_by_participant:
            raise NegotiationError("NEGOTIATION_OFFERS_INCOMPLETE", "both bounded offers are required")
        validate_joint_terms(
            request.terms,
            buyer,
            seller,
            offer_by_participant[buyer.participant_id],
            offer_by_participant[seller.participant_id],
            now_ms=self.clock(),
        )
        proof_rows = await self.repo.proofs(session_id)
        proof_by_participant = {
            row.participant_id: proof_model(row)
            for row in proof_rows
            if row.terms_digest == expected_terms_digest
        }
        acceptance_rows = await self.repo.acceptances(session_id)
        acceptance_by_participant = {
            row.participant_id: acceptance_model(row)
            for row in acceptance_rows
            if row.terms_digest == expected_terms_digest
        }
        required_ids = {buyer.participant_id, seller.participant_id}
        if set(proof_by_participant) != required_ids or set(acceptance_by_participant) != required_ids:
            raise NegotiationError("AGREEMENT_BINDINGS_INCOMPLETE", "both proofs and co-signatures are required")
        for participant in (buyer, seller):
            self.proof_provider.verify(
                proof_by_participant[participant.participant_id],
                participant=participant,
                expected_terms_digest=expected_terms_digest,
                now_ms=self.clock(),
            )
            verify_acceptance(
                acceptance_by_participant[participant.participant_id],
                participant,
                session.domain,
                expected_terms_digest=expected_terms_digest,
                now_ms=self.clock(),
            )
        buyer_proof, seller_proof = proof_by_participant[buyer.participant_id], proof_by_participant[seller.participant_id]
        buyer_acceptance = acceptance_by_participant[buyer.participant_id]
        seller_acceptance = acceptance_by_participant[seller.participant_id]
        agreement_id = _uuid("agreement", expected_terms_digest)
        now = self.clock()
        unsigned = AgreementArtifactV1(
            environment=session.environment,
            session_id=session_id,
            agreement_id=agreement_id,
            buyer_principal_id=buyer.principal_id,
            buyer_agent_id=buyer.agent_id,
            seller_principal_id=seller.principal_id,
            seller_agent_id=seller.agent_id,
            asset=request.terms.asset,
            settlement_asset=request.terms.settlement_asset,
            agreed_quantity=request.terms.agreed_quantity,
            agreed_price=request.terms.agreed_price,
            settlement_deadline=request.terms.settlement_deadline,
            buyer_mandate_commitment=buyer.mandate_commitment,
            seller_mandate_commitment=seller.mandate_commitment,
            buyer_proof_digest=buyer_proof.proof_digest,
            seller_proof_digest=seller_proof.proof_digest,
            buyer_agreement_nonce=buyer_acceptance.agreement_nonce,
            seller_agreement_nonce=seller_acceptance.agreement_nonce,
            buyer_signature=buyer_acceptance.signature,
            seller_signature=seller_acceptance.signature,
            domain=session.domain,
            terms_digest=expected_terms_digest,
            artifact_digest="0x" + "0" * 64,
            fill_policy=request.terms.fill_policy,
            status="AGREED",
            created_at=now,
        )
        artifact = unsigned.model_copy(update={"artifact_digest": artifact_digest(unsigned)})
        verify_artifact(artifact)
        row = AgreementArtifactRow(
            agreement_id=agreement_id,
            session_id=session_id,
            terms_digest=expected_terms_digest,
            artifact_digest=artifact.artifact_digest,
            terms_json=dump_json(request.terms),
            artifact_json=dump_json(artifact),
            status=artifact.status,
            version=0,
            created_at=now,
            updated_at=now,
        )
        self.db.add(row)
        if request.residual_quantity > 0:
            owner = next(
                (item for item in participants if item.participant_id == request.residual_owner_participant_id),
                None,
            )
            expected_role = {
                "BUY": ParticipantRole.BUYER,
                "SELL": ParticipantRole.SELLER,
            }[request.residual_side]
            if owner is None or owner.role != expected_role:
                raise NegotiationError("RESIDUAL_OWNER_MISMATCH", "residual owner and side do not match")
            residual = ResidualPositionV1(
                residual_id=_uuid("residual", agreement_id),
                agreement_id=agreement_id,
                session_id=session_id,
                owner_principal_id=owner.principal_id,
                owner_agent_id=owner.agent_id,
                asset=request.terms.asset,
                side=request.residual_side,
                quantity=request.residual_quantity,
                created_at=now,
                updated_at=now,
                version=0,
            )
            self.db.add(ResidualPositionRow(
                residual_id=residual.residual_id,
                agreement_id=agreement_id,
                session_id=session_id,
                owner_principal_id=residual.owner_principal_id,
                owner_agent_id=residual.owner_agent_id,
                residual_json=dump_json(residual),
                status=residual.status.value,
                version=0,
                created_at=now,
                updated_at=now,
            ))
        session_row.status = SessionStatus.AGREED.value
        session_row.version += 1
        session_row.updated_at = now
        await self._event(session_id, "AGREEMENT_ARTIFACT_CREATED", {
            "agreement_id": agreement_id,
            "terms_digest": expected_terms_digest,
            "artifact_digest": artifact.artifact_digest,
        })
        if request.residual_quantity > 0:
            await self._event(session_id, "RESIDUAL_RETURNED", {
                "owner_agent_id": owner.agent_id,
                "side": request.residual_side,
                "quantity": str(request.residual_quantity),
                "automatic_external_execution": False,
            })
        await self.db.commit()
        return artifact

    async def settle(self, agreement_id: str, request: SettleAgreementRequest):
        agreement_row = self._require_row(
            await self.repo.agreement(agreement_id), "AGREEMENT_NOT_FOUND", "agreement was not found"
        )
        existing = await self.repo.settlement_for(agreement_id)
        if existing:
            return settlement_model(existing)
        if agreement_row.version != request.expected_version:
            raise NegotiationError("AGREEMENT_VERSION_CONFLICT", "agreement version changed")
        artifact = agreement_model(agreement_row)
        if self.clock() >= artifact.settlement_deadline:
            raise NegotiationError("AGREEMENT_SETTLEMENT_EXPIRED", "settlement deadline has passed")
        verify_artifact(artifact)
        if artifact.fill_policy == FillPolicy.ALL_OR_NONE and not request.external_residual_ready:
            status = "ABORTED_AND_RELEASED"
            agreement_status = "ABORTED"
            session_status = SessionStatus.ABORTED.value
        else:
            status = "SETTLED"
            agreement_status = "SETTLED"
            session_status = SessionStatus.SETTLED.value
        now = self.clock()
        settlement = NegotiationSettlementV1(
            settlement_id=_uuid("negotiation-settlement", agreement_id),
            agreement_id=agreement_id,
            session_id=artifact.session_id,
            terms_digest=artifact.terms_digest,
            quantity=artifact.agreed_quantity,
            price=artifact.agreed_price,
            status=status,
            settled_at=now,
        )
        self.db.add(NegotiationSettlementRow(
            settlement_id=settlement.settlement_id,
            agreement_id=agreement_id,
            session_id=artifact.session_id,
            settlement_json=dump_json(settlement),
            settled_at=now,
        ))
        agreement_row.status = agreement_status
        agreement_row.version += 1
        agreement_row.updated_at = now
        session_row = await self.repo.session(artifact.session_id)
        session_row.status = session_status
        session_row.version += 1
        session_row.updated_at = now
        await self._event(artifact.session_id, "AGREED_PORTION_SETTLED" if status == "SETTLED" else "ALL_OR_NONE_RELEASED", {
            "agreement_id": agreement_id,
            "quantity": str(artifact.agreed_quantity),
            "residual_unchanged": True,
        })
        await self.db.commit()
        return settlement

    async def act_on_residual(
        self, residual_id: str, request: CreateResidualActionRequest
    ) -> tuple[ResidualActionRequestV1, str | None]:
        residual_row = self._require_row(
            await self.repo.residual(residual_id), "RESIDUAL_NOT_FOUND", "residual was not found"
        )
        replay_result = await self.db.execute(
            select(ResidualActionRow).where(
                ResidualActionRow.residual_id == residual_id,
                ResidualActionRow.action_nonce == request.action_nonce,
            )
        )
        replay = replay_result.scalar_one_or_none()
        if replay:
            prior = action_model(replay)
            comparable = {
                "owner_principal_id": prior.owner_principal_id,
                "owner_agent_id": prior.owner_agent_id,
                "action": prior.action,
                "action_nonce": prior.action_nonce,
                "deadline": prior.deadline,
                "expected_residual_version": prior.expected_residual_version,
                "approved_venues": prior.approved_venues,
                "maximum_slippage_bps": prior.maximum_slippage_bps,
                "settlement_recipient": prior.settlement_recipient,
                "limit_condition_commitment": prior.limit_condition_commitment,
                "gas_budget": prior.gas_budget,
                "delegated_agent_id": prior.delegated_agent_id,
            }
            if comparable != request.model_dump(mode="python"):
                raise NegotiationError("RESIDUAL_ACTION_NONCE_REPLAY", "action nonce was reused")
            return prior, replay.execution_job_id
        residual = residual_model(residual_row)
        action = build_action(residual, request, now_ms=self.clock())
        execution_job_id = None
        next_session_id = None
        status_by_action = {
            ResidualAction.CONTINUE_NEGOTIATION: ResidualStatus.CONTINUING_NEGOTIATION,
            ResidualAction.DIRECT_ROUTE_MOCK: ResidualStatus.DIRECT_ROUTE_REQUESTED,
            ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK: ResidualStatus.DELEGATED_TO_EDGE,
            ResidualAction.CARRY_FORWARD: ResidualStatus.CARRIED_FORWARD,
            ResidualAction.CANCEL: ResidualStatus.CANCELLED,
        }
        if action.action in {
            ResidualAction.DIRECT_ROUTE_MOCK,
            ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK,
        }:
            execution_job_id = _uuid("residual-execution-job", action.action_digest)
            self.db.add(ExecutionJobRow(
                execution_job_id=execution_job_id,
                settlement_id=f"residual:{action.action_id}",
                trace_id=residual.session_id,
                symbol=f"{residual.asset}/USDT",
                side=residual.side,
                net_quantity=str(residual.quantity),
                constraints_json=dump_json({
                    "source": "EXPLICIT_RESIDUAL_ACTION",
                    "action_digest": action.action_digest,
                    "approved_venues": action.approved_venues,
                    "maximum_slippage_bps": action.maximum_slippage_bps,
                    "settlement_recipient": action.settlement_recipient,
                    "child_mandate": action.child_mandate,
                }),
                router_mode="MOCK",
                status="PENDING",
                attempt_count=0,
                max_attempts=3,
                next_attempt_at=self.clock(),
                created_at=self.clock(),
                updated_at=self.clock(),
                version=0,
            ))
        elif action.action == ResidualAction.CONTINUE_NEGOTIATION:
            next_session_id = _uuid("residual-continuation", action.action_digest)
            original_session = self._require_row(
                await self.repo.session(residual.session_id),
                "NEGOTIATION_SESSION_NOT_FOUND",
                "originating session was not found",
            )
            continuation_nonce = f"residual-{action.action_digest[2:34]}"
            self.db.add(NegotiationSessionRow(
                session_id=next_session_id,
                environment=original_session.environment,
                compatibility_tag=original_session.compatibility_tag,
                session_nonce=continuation_nonce,
                deadline=action.deadline,
                status=SessionStatus.OPEN.value,
                domain_json=original_session.domain_json,
                version=0,
                created_at=self.clock(),
                updated_at=self.clock(),
            ))
            await self._event(next_session_id, "RESIDUAL_CONTINUATION_OPENED", {
                "originating_residual_id": residual_id,
                "owner_agent_id": residual.owner_agent_id,
                "side": residual.side,
                "quantity": str(residual.quantity),
                "original_complete_target_disclosed": False,
            })
        residual_row.status = status_by_action[action.action].value
        residual_row.version += 1
        residual_row.updated_at = self.clock()
        residual_row.residual_json = dump_json(residual.model_copy(update={
            "status": status_by_action[action.action],
            "version": residual.version + 1,
            "updated_at": self.clock(),
        }))
        self.db.add(ResidualActionRow(
            action_id=action.action_id,
            residual_id=residual_id,
            action_digest=action.action_digest,
            action_nonce=action.action_nonce,
            action=action.action.value,
            request_json=dump_json(action),
            execution_job_id=execution_job_id,
            next_session_id=next_session_id,
            created_at=action.created_at,
        ))
        await self._event(residual.session_id, "RESIDUAL_ACTION_ACCEPTED", {
            "residual_id": residual_id,
            "action_id": action.action_id,
            "action": action.action.value,
            "execution_job_id": execution_job_id,
        })
        await self.db.commit()
        return action, execution_job_id

    async def get_agreement(self, agreement_id: str):
        row = self._require_row(
            await self.repo.agreement(agreement_id), "AGREEMENT_NOT_FOUND", "agreement was not found"
        )
        artifact = agreement_model(row)
        verify_artifact(artifact)
        terms = load_json(row.terms_json)
        if terms_digest(AgreementTermsV1.model_validate(terms)) != artifact.terms_digest:
            raise NegotiationError("AGREEMENT_TERMS_TAMPERED", "persisted terms digest mismatch")
        return artifact

    async def get_residual(self, residual_id: str):
        row = self._require_row(
            await self.repo.residual(residual_id), "RESIDUAL_NOT_FOUND", "residual was not found"
        )
        return residual_model(row)

    async def get_action(self, action_id: str):
        row = self._require_row(
            await self.repo.action(action_id), "RESIDUAL_ACTION_NOT_FOUND", "action was not found"
        )
        return {"action": action_model(row), "execution_job_id": row.execution_job_id, "next_session_id": row.next_session_id}

    async def get_session(self, session_id: str) -> PrivateNegotiationViewV1:
        session_row = self._require_row(
            await self.repo.session(session_id), "NEGOTIATION_SESSION_NOT_FOUND", "session was not found"
        )
        agreement_result = await self.db.execute(
            select(AgreementArtifactRow).where(AgreementArtifactRow.session_id == session_id)
        )
        agreement_row = agreement_result.scalar_one_or_none()
        residual_row = await self.repo.residual_for(agreement_row.agreement_id) if agreement_row else None
        settlement_row = await self.repo.settlement_for(agreement_row.agreement_id) if agreement_row else None
        actions = await self.repo.actions(residual_row.residual_id) if residual_row else []
        jobs = await self.repo.execution_jobs(residual_row.residual_id) if residual_row else []
        events = await self.repo.events(session_id)
        return PrivateNegotiationViewV1(
            session=session_model(session_row),
            participants=[participant_model(row) for row in await self.repo.participants(session_id)],
            offers=[offer_model(row) for row in await self.repo.offers(session_id)],
            proofs=[proof_model(row) for row in await self.repo.proofs(session_id)],
            acceptances=[acceptance_model(row) for row in await self.repo.acceptances(session_id)],
            agreement=agreement_model(agreement_row) if agreement_row else None,
            settlement=settlement_model(settlement_row) if settlement_row else None,
            residual=residual_model(residual_row) if residual_row else None,
            residual_actions=[action_model(row) for row in actions],
            execution_jobs=[{
                "execution_job_id": row.execution_job_id,
                "status": row.status,
                "router_mode": row.router_mode,
                "source": "EXPLICIT_RESIDUAL_ACTION",
            } for row in jobs],
            lifecycle=[{
                "sequence": row.sequence,
                "event_type": row.event_type,
                "payload": load_json(row.payload_json),
                "created_at": row.created_at,
            } for row in events],
            privacy_boundary={
                "private_agent_state": "retained locally",
                "ciphermesh_visible_state": "commitments, bounded offers, proofs, co-signed agreement, settlement and residual choice",
                "proof_mode": self.proof_provider.mode,
                "zk_status": self.proof_provider.zk_status,
                "real_zk_negotiation": False,
            },
        )
