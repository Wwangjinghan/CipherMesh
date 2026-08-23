"""Closed protocol and HTTP schemas that deliberately exclude private mandates."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from eth_utils import to_checksum_address
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .canonical import decimal_text, require_digest
from .domain import (
    FillPolicy,
    ParticipantRole,
    ResidualAction,
    ResidualStatus,
    SCHEMA_VERSION,
    SessionStatus,
)


Identifier = Annotated[str, Field(min_length=1, max_length=128)]
Nonce = Annotated[str, Field(min_length=8, max_length=128)]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    def public_dict(self) -> dict:
        return self.model_dump(mode="json")


def strict_decimal(value: object, *, field: str, positive: bool = True) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{field} must be a decimal string or integer")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} is not a valid decimal") from exc
    if not parsed.is_finite() or (positive and parsed <= 0) or (not positive and parsed < 0):
        raise ValueError(f"{field} is outside the allowed range")
    if parsed.as_tuple().exponent < -8:
        raise ValueError(f"{field} supports at most 8 decimal places")
    return parsed


def _digest(value: str, info) -> str:
    return require_digest(value, field=info.field_name)


def _address(value: str, info) -> str:
    try:
        return to_checksum_address(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{info.field_name} must be a valid EVM address") from exc


class NegotiationDomainV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    environment: Identifier
    chain_id: int = Field(ge=0, le=2**63 - 1)
    verifying_contract: str

    _valid_address = field_validator("verifying_contract")(_address)


class MandateCommitmentV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    environment: Identifier
    session_id: Identifier
    participant_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    role: ParticipantRole
    compatibility_tag: Identifier
    mandate_commitment: str
    commitment_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)

    _valid_digest = field_validator("mandate_commitment")(_digest)


class NegotiationSessionV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    session_id: Identifier
    environment: Identifier
    compatibility_tag: Identifier
    session_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    status: SessionStatus
    domain: NegotiationDomainV1
    version: int = Field(ge=0)
    created_at: int = Field(ge=0, le=2**63 - 1)
    updated_at: int = Field(ge=0, le=2**63 - 1)


class SessionParticipantV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    participant_id: Identifier
    session_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    agent_signer_address: str
    role: ParticipantRole
    mandate_commitment: str
    compatibility_tag: Identifier
    participant_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    status: Literal["ACTIVE", "COMMITTED", "VALIDATED"] = "ACTIVE"
    created_at: int = Field(ge=0, le=2**63 - 1)

    _valid_address = field_validator("agent_signer_address")(_address)
    _valid_digest = field_validator("mandate_commitment")(_digest)


class BoundedOfferV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    offer_id: Identifier
    session_id: Identifier
    participant_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    role: ParticipantRole
    asset: Identifier
    settlement_asset: Identifier
    public_quantity: Decimal
    public_price: Decimal
    compatibility_tag: Identifier
    offer_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    created_at: int = Field(ge=0, le=2**63 - 1)

    @field_validator("public_quantity", "public_price", mode="before")
    @classmethod
    def decimal_fields(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name)


class CounterOfferCommitmentV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    session_id: Identifier
    participant_id: Identifier
    offer_id: Identifier
    offer_digest: str
    terms_digest: str
    commitment_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)

    _valid_digests = field_validator("offer_digest", "terms_digest")(_digest)


class NegotiationProofClaimsV1(ClosedModel):
    authority_valid: bool
    quantity_within_mandate: bool
    price_within_private_limit: bool
    funding_or_inventory_sufficient: bool
    mandate_active: bool
    nonce_unused: bool
    terms_digest_accepted: bool

    def all_satisfied(self) -> bool:
        return all(self.model_dump().values())


class NegotiationProofEnvelopeV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    proof_id: Identifier
    session_id: Identifier
    participant_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    mandate_commitment: str
    offer_id: Identifier
    terms_digest: str
    public_inputs_digest: str
    proof_digest: str
    proof_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    proof_mode: Literal["FIXTURE", "MOCK"]
    zk_status: Literal["SIMULATED"] = "SIMULATED"
    real_zk_negotiation: Literal[False] = False
    claims: NegotiationProofClaimsV1
    verified: bool

    _valid_digests = field_validator(
        "mandate_commitment", "terms_digest", "public_inputs_digest", "proof_digest"
    )(_digest)


class AgreementTermsV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    environment: Identifier
    session_id: Identifier
    buyer_participant_id: Identifier
    seller_participant_id: Identifier
    asset: Identifier
    settlement_asset: Identifier
    agreed_quantity: Decimal
    agreed_price: Decimal
    settlement_deadline: int = Field(ge=0, le=2**63 - 1)
    fill_policy: FillPolicy = FillPolicy.PARTIAL_FINAL

    @field_validator("agreed_quantity", "agreed_price", mode="before")
    @classmethod
    def decimal_fields(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name)


class TermsAcceptanceV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    session_id: Identifier
    participant_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    agent_signer_address: str
    terms_digest: str
    agreement_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    signature: str = Field(min_length=132, max_length=132)

    _valid_address = field_validator("agent_signer_address")(_address)
    _valid_digest = field_validator("terms_digest")(_digest)

    @field_validator("signature")
    @classmethod
    def signature_shape(cls, value: str) -> str:
        if not value.startswith("0x"):
            raise ValueError("signature must be 0x-prefixed")
        bytes.fromhex(value[2:])
        return value


class AgreementArtifactV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    environment: Identifier
    session_id: Identifier
    agreement_id: Identifier
    buyer_principal_id: Identifier
    buyer_agent_id: Identifier
    seller_principal_id: Identifier
    seller_agent_id: Identifier
    asset: Identifier
    settlement_asset: Identifier
    agreed_quantity: Decimal
    agreed_price: Decimal
    settlement_deadline: int = Field(ge=0, le=2**63 - 1)
    buyer_mandate_commitment: str
    seller_mandate_commitment: str
    buyer_proof_digest: str
    seller_proof_digest: str
    buyer_agreement_nonce: Nonce
    seller_agreement_nonce: Nonce
    buyer_signature: str
    seller_signature: str
    domain: NegotiationDomainV1
    terms_digest: str
    artifact_digest: str
    fill_policy: FillPolicy
    status: Literal["AGREED", "VALIDATED", "SETTLED", "ABORTED"]
    created_at: int = Field(ge=0, le=2**63 - 1)

    @field_validator("agreed_quantity", "agreed_price", mode="before")
    @classmethod
    def decimal_fields(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name)

    _valid_digests = field_validator(
        "buyer_mandate_commitment", "seller_mandate_commitment",
        "buyer_proof_digest", "seller_proof_digest", "terms_digest", "artifact_digest",
    )(_digest)


class ResidualPositionV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    residual_id: Identifier
    agreement_id: Identifier
    session_id: Identifier
    owner_principal_id: Identifier
    owner_agent_id: Identifier
    asset: Identifier
    side: Literal["BUY", "SELL"]
    quantity: Decimal
    status: ResidualStatus = ResidualStatus.RETURNED_TO_ORIGINATING_AGENT
    created_at: int = Field(ge=0, le=2**63 - 1)
    updated_at: int = Field(ge=0, le=2**63 - 1)
    version: int = Field(ge=0)

    @field_validator("quantity", mode="before")
    @classmethod
    def quantity_field(cls, value: object) -> Decimal:
        return strict_decimal(value, field="quantity", positive=False)


class BoundedChildMandateV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    child_mandate_id: Identifier
    residual_id: Identifier
    owner_principal_id: Identifier
    delegated_agent_id: Identifier
    asset: Identifier
    side: Literal["BUY", "SELL"]
    maximum_quantity: Decimal
    approved_venues: list[Identifier] = Field(min_length=1, max_length=8)
    limit_condition_commitment: str
    maximum_slippage_bps: int = Field(ge=0, le=10_000)
    deadline: int = Field(ge=0, le=2**63 - 1)
    gas_budget: Decimal
    unique_nonce: Nonce
    settlement_recipient: str

    @field_validator("maximum_quantity", "gas_budget", mode="before")
    @classmethod
    def decimal_fields(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name, positive=False)

    _valid_digest = field_validator("limit_condition_commitment")(_digest)
    _valid_recipient = field_validator("settlement_recipient")(_address)


class ResidualActionRequestV1(ClosedModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    action_id: Identifier
    residual_id: Identifier
    owner_principal_id: Identifier
    owner_agent_id: Identifier
    action: ResidualAction
    action_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    expected_residual_version: int = Field(ge=0)
    approved_venues: list[Identifier] = Field(default_factory=list, max_length=8)
    maximum_slippage_bps: int = Field(default=0, ge=0, le=10_000)
    settlement_recipient: str | None = None
    limit_condition_commitment: str | None = None
    gas_budget: Decimal = Decimal("0")
    delegated_agent_id: str | None = None
    child_mandate: BoundedChildMandateV1 | None = None
    action_digest: str
    created_at: int = Field(ge=0, le=2**63 - 1)

    @field_validator("gas_budget", mode="before")
    @classmethod
    def gas_budget_field(cls, value: object) -> Decimal:
        return strict_decimal(value, field="gas_budget", positive=False)

    _valid_digest = field_validator("action_digest")(_digest)

    @model_validator(mode="after")
    def action_fields_match(self) -> "ResidualActionRequestV1":
        route_actions = {
            ResidualAction.DIRECT_ROUTE_MOCK,
            ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK,
        }
        if self.action in route_actions:
            if not self.approved_venues or self.settlement_recipient is None:
                raise ValueError("route actions require approved venues and recipient")
        if self.action == ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK and self.child_mandate is None:
            raise ValueError("edge delegation requires a bounded child mandate")
        if self.action != ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK and self.child_mandate is not None:
            raise ValueError("child mandate is only valid for edge delegation")
        return self


class NegotiationSettlementV1(ClosedModel):
    settlement_id: Identifier
    agreement_id: Identifier
    session_id: Identifier
    terms_digest: str
    quantity: Decimal
    price: Decimal
    status: Literal["SETTLED", "ABORTED_AND_RELEASED"]
    settled_at: int = Field(ge=0, le=2**63 - 1)

    _valid_digest = field_validator("terms_digest")(_digest)


class PrivateNegotiationViewV1(ClosedModel):
    session: NegotiationSessionV1
    participants: list[SessionParticipantV1]
    offers: list[BoundedOfferV1]
    proofs: list[NegotiationProofEnvelopeV1]
    acceptances: list[TermsAcceptanceV1]
    agreement: AgreementArtifactV1 | None
    settlement: NegotiationSettlementV1 | None
    residual: ResidualPositionV1 | None
    residual_actions: list[ResidualActionRequestV1]
    execution_jobs: list[dict]
    lifecycle: list[dict]
    privacy_boundary: dict[str, str | bool]


class CreateSessionRequest(ClosedModel):
    environment: Identifier = "demo-offline"
    compatibility_tag: Identifier
    session_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    chain_id: int = Field(default=31337, ge=0, le=2**63 - 1)
    verifying_contract: str

    _valid_address = field_validator("verifying_contract")(_address)


class AddParticipantRequest(ClosedModel):
    participant_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    agent_signer_address: str
    role: ParticipantRole
    mandate_commitment: str
    compatibility_tag: Identifier
    participant_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)

    _valid_address = field_validator("agent_signer_address")(_address)
    _valid_digest = field_validator("mandate_commitment")(_digest)


class SubmitOfferRequest(ClosedModel):
    offer_id: Identifier
    participant_id: Identifier
    principal_id: Identifier
    agent_id: Identifier
    role: ParticipantRole
    asset: Identifier
    settlement_asset: Identifier
    public_quantity: Decimal
    public_price: Decimal
    compatibility_tag: Identifier
    offer_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)

    @field_validator("public_quantity", "public_price", mode="before")
    @classmethod
    def decimal_fields(cls, value: object, info) -> Decimal:
        return strict_decimal(value, field=info.field_name)


class SubmitProofRequest(ClosedModel):
    envelope: NegotiationProofEnvelopeV1


class CommitTermsRequest(ClosedModel):
    acceptance: TermsAcceptanceV1


class FinalizeAgreementRequest(ClosedModel):
    terms: AgreementTermsV1
    residual_owner_participant_id: Identifier | None = None
    residual_side: Literal["BUY", "SELL"] | None = None
    residual_quantity: Decimal = Decimal("0")

    @field_validator("residual_quantity", mode="before")
    @classmethod
    def residual_quantity_field(cls, value: object) -> Decimal:
        return strict_decimal(value, field="residual_quantity", positive=False)

    @model_validator(mode="after")
    def residual_fields_match(self) -> "FinalizeAgreementRequest":
        provided = [self.residual_owner_participant_id is not None, self.residual_side is not None]
        if self.residual_quantity > 0 and not all(provided):
            raise ValueError("positive residual requires owner participant and side")
        if self.residual_quantity == 0 and any(provided):
            raise ValueError("zero residual cannot declare an owner or side")
        return self


class SettleAgreementRequest(ClosedModel):
    expected_version: int = Field(ge=0)
    external_residual_ready: bool = False


class CreateResidualActionRequest(ClosedModel):
    owner_principal_id: Identifier
    owner_agent_id: Identifier
    action: ResidualAction
    action_nonce: Nonce
    deadline: int = Field(ge=0, le=2**63 - 1)
    expected_residual_version: int = Field(ge=0)
    approved_venues: list[Identifier] = Field(default_factory=list, max_length=8)
    maximum_slippage_bps: int = Field(default=0, ge=0, le=10_000)
    settlement_recipient: str | None = None
    limit_condition_commitment: str | None = None
    gas_budget: Decimal = Decimal("0")
    delegated_agent_id: str | None = None

    @field_validator("gas_budget", mode="before")
    @classmethod
    def gas_budget_field(cls, value: object) -> Decimal:
        return strict_decimal(value, field="gas_budget", positive=False)

    @field_validator("settlement_recipient")
    @classmethod
    def recipient_if_present(cls, value: str | None, info) -> str | None:
        return value if value is None else _address(value, info)

    @field_validator("limit_condition_commitment")
    @classmethod
    def digest_if_present(cls, value: str | None, info) -> str | None:
        return value if value is None else _digest(value, info)

    @model_validator(mode="after")
    def bounded_action_fields(self) -> "CreateResidualActionRequest":
        route_actions = {
            ResidualAction.DIRECT_ROUTE_MOCK,
            ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK,
        }
        if self.action in route_actions:
            if not self.approved_venues or self.settlement_recipient is None:
                raise ValueError("route actions require approved venues and recipient")
        elif any([
            self.approved_venues,
            self.settlement_recipient is not None,
            self.limit_condition_commitment is not None,
            self.delegated_agent_id is not None,
            self.gas_budget != 0,
        ]):
            raise ValueError("non-route actions cannot carry execution authority")
        if self.action == ResidualAction.DELEGATE_EDGE_EXECUTION_MOCK:
            if self.delegated_agent_id is None or self.limit_condition_commitment is None:
                raise ValueError("edge delegation requires agent and limit commitment")
        elif self.delegated_agent_id is not None:
            raise ValueError("delegated agent is only valid for edge delegation")
        return self


class CreateDemoRequest(ClosedModel):
    deterministic_seed: Literal[17] = 17
