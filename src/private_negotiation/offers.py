"""Bounded public-offer and jointly supplied terms validation."""

from __future__ import annotations

import uuid

from .canonical import digest_object
from .domain import NegotiationError, ParticipantRole
from .schemas import AgreementTermsV1, BoundedOfferV1, SessionParticipantV1


_OFFER_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL, "ciphermesh:private-negotiation:bounded-offer:v1"
)


def derive_offer_id(
    *, session_id: str, participant_id: str, role: ParticipantRole | str
) -> str:
    """Derive a stable offer identifier without crossing session boundaries."""

    material = f"{session_id}:{participant_id}:{ParticipantRole(role).value}:1"
    return str(uuid.uuid5(_OFFER_NAMESPACE, material))


def bounded_offer_digest(offer: BoundedOfferV1) -> str:
    """Digest client-controlled offer content, excluding server creation time."""

    return digest_object(
        "BOUNDED_OFFER",
        offer.model_dump(mode="python", exclude={"created_at"}),
    )


def validate_offer(
    offer: BoundedOfferV1,
    participant: SessionParticipantV1,
    *,
    session_id: str,
    compatibility_tag: str,
    now_ms: int,
) -> None:
    bindings = {
        "CROSS_SESSION_ARTIFACT": offer.session_id == session_id,
        "PARTICIPANT_MISMATCH": offer.participant_id == participant.participant_id,
        "PRINCIPAL_MISMATCH": offer.principal_id == participant.principal_id,
        "AGENT_MISMATCH": offer.agent_id == participant.agent_id,
        "ROLE_MISMATCH": offer.role == participant.role,
        "COMPATIBILITY_TAG_MISMATCH": offer.compatibility_tag == compatibility_tag,
    }
    failures = [code for code, valid in bindings.items() if not valid]
    if failures:
        raise NegotiationError(failures[0], "bounded offer identity or session binding failed")
    if now_ms >= offer.deadline:
        raise NegotiationError("OFFER_EXPIRED", "bounded offer has expired")


def validate_joint_terms(
    terms: AgreementTermsV1,
    buyer: SessionParticipantV1,
    seller: SessionParticipantV1,
    buyer_offer: BoundedOfferV1,
    seller_offer: BoundedOfferV1,
    *,
    now_ms: int,
) -> None:
    if buyer.role != ParticipantRole.BUYER or seller.role != ParticipantRole.SELLER:
        raise NegotiationError("PARTICIPANT_ROLE_MISMATCH", "agreement requires one buyer and one seller")
    bindings = {
        "CROSS_SESSION_ARTIFACT": all(
            item == terms.session_id
            for item in [buyer.session_id, seller.session_id, buyer_offer.session_id, seller_offer.session_id]
        ),
        "BUYER_PARTICIPANT_MISMATCH": terms.buyer_participant_id == buyer.participant_id,
        "SELLER_PARTICIPANT_MISMATCH": terms.seller_participant_id == seller.participant_id,
        "ASSET_MISMATCH": buyer_offer.asset == seller_offer.asset == terms.asset,
        "SETTLEMENT_ASSET_MISMATCH": (
            buyer_offer.settlement_asset == seller_offer.settlement_asset == terms.settlement_asset
        ),
    }
    failures = [code for code, valid in bindings.items() if not valid]
    if failures:
        raise NegotiationError(failures[0], "joint terms do not bind both participant offers")
    if terms.agreed_quantity > min(buyer_offer.public_quantity, seller_offer.public_quantity):
        raise NegotiationError("AGREED_QUANTITY_EXCEEDS_OFFER", "agreed quantity exceeds a bounded offer")
    if not seller_offer.public_price <= terms.agreed_price <= buyer_offer.public_price:
        raise NegotiationError("AGREED_PRICE_OUTSIDE_PUBLIC_OFFERS", "agreed price is not jointly acceptable")
    if now_ms >= terms.settlement_deadline:
        raise NegotiationError("AGREEMENT_TERMS_EXPIRED", "settlement deadline has passed")
