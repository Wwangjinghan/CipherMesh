"""add public-only private negotiation protocol state

Revision ID: 0005_private_negotiation
Revises: 0004_testnet_settlement
Create Date: 2026-08-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005_private_negotiation"
down_revision: Union[str, None] = "0004_testnet_settlement"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "negotiation_sessions",
        sa.Column("session_id", sa.String(), primary_key=True),
        sa.Column("environment", sa.String(), nullable=False),
        sa.Column("compatibility_tag", sa.String(), nullable=False),
        sa.Column("session_nonce", sa.String(), nullable=False),
        sa.Column("deadline", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("domain_json", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("environment", "session_nonce", name="uq_negotiation_session_nonce"),
    )
    op.create_index("ix_negotiation_sessions_tag", "negotiation_sessions", ["compatibility_tag"])
    op.create_index("ix_negotiation_sessions_status", "negotiation_sessions", ["status"])
    op.create_table(
        "negotiation_participants",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("participant_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("principal_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("agent_signer_address", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("mandate_commitment", sa.String(), nullable=False),
        sa.Column("compatibility_tag", sa.String(), nullable=False),
        sa.Column("participant_nonce", sa.String(), nullable=False),
        sa.Column("deadline", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("session_id", "participant_id", name="uq_negotiation_participant"),
        sa.UniqueConstraint("session_id", "participant_nonce", name="uq_negotiation_participant_nonce"),
        sa.UniqueConstraint("session_id", "role", name="uq_negotiation_participant_role"),
    )
    op.create_index("ix_negotiation_participants_session", "negotiation_participants", ["session_id"])
    op.create_index("ix_negotiation_participants_id", "negotiation_participants", ["participant_id"])
    op.create_table(
        "negotiation_offers",
        sa.Column("offer_id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("participant_id", sa.String(), nullable=False),
        sa.Column("offer_json", sa.Text(), nullable=False),
        sa.Column("offer_nonce", sa.String(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("session_id", "offer_nonce", name="uq_negotiation_offer_nonce"),
        sa.UniqueConstraint("session_id", "participant_id", name="uq_negotiation_offer_participant"),
    )
    op.create_index("ix_negotiation_offers_session", "negotiation_offers", ["session_id"])
    op.create_table(
        "negotiation_proofs",
        sa.Column("proof_id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("participant_id", sa.String(), nullable=False),
        sa.Column("terms_digest", sa.String(), nullable=False),
        sa.Column("proof_digest", sa.String(), nullable=False, unique=True),
        sa.Column("proof_nonce", sa.String(), nullable=False),
        sa.Column("envelope_json", sa.Text(), nullable=False),
        sa.Column("verified_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("session_id", "proof_nonce", name="uq_negotiation_proof_nonce"),
        sa.UniqueConstraint("session_id", "participant_id", "terms_digest", name="uq_negotiation_proof_scope"),
    )
    op.create_index("ix_negotiation_proofs_session", "negotiation_proofs", ["session_id"])
    op.create_index("ix_negotiation_proofs_terms", "negotiation_proofs", ["terms_digest"])
    op.create_table(
        "negotiation_acceptances",
        sa.Column("acceptance_id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("participant_id", sa.String(), nullable=False),
        sa.Column("terms_digest", sa.String(), nullable=False),
        sa.Column("agreement_nonce", sa.String(), nullable=False),
        sa.Column("acceptance_json", sa.Text(), nullable=False),
        sa.Column("verified_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("session_id", "agreement_nonce", name="uq_negotiation_agreement_nonce"),
        sa.UniqueConstraint("session_id", "participant_id", "terms_digest", name="uq_negotiation_acceptance_scope"),
    )
    op.create_index("ix_negotiation_acceptances_session", "negotiation_acceptances", ["session_id"])
    op.create_index("ix_negotiation_acceptances_terms", "negotiation_acceptances", ["terms_digest"])
    op.create_table(
        "agreement_artifacts",
        sa.Column("agreement_id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False, unique=True),
        sa.Column("terms_digest", sa.String(), nullable=False, unique=True),
        sa.Column("artifact_digest", sa.String(), nullable=False, unique=True),
        sa.Column("terms_json", sa.Text(), nullable=False),
        sa.Column("artifact_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_agreement_artifacts_session", "agreement_artifacts", ["session_id"])
    op.create_table(
        "negotiation_settlements",
        sa.Column("settlement_id", sa.String(), primary_key=True),
        sa.Column("agreement_id", sa.String(), nullable=False, unique=True),
        sa.Column("session_id", sa.String(), nullable=False, unique=True),
        sa.Column("settlement_json", sa.Text(), nullable=False),
        sa.Column("settled_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_negotiation_settlements_agreement", "negotiation_settlements", ["agreement_id"])
    op.create_table(
        "residual_positions",
        sa.Column("residual_id", sa.String(), primary_key=True),
        sa.Column("agreement_id", sa.String(), nullable=False, unique=True),
        sa.Column("session_id", sa.String(), nullable=False, unique=True),
        sa.Column("owner_principal_id", sa.String(), nullable=False),
        sa.Column("owner_agent_id", sa.String(), nullable=False),
        sa.Column("residual_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_residual_positions_agreement", "residual_positions", ["agreement_id"])
    op.create_table(
        "residual_action_requests",
        sa.Column("action_id", sa.String(), primary_key=True),
        sa.Column("residual_id", sa.String(), nullable=False),
        sa.Column("action_digest", sa.String(), nullable=False, unique=True),
        sa.Column("action_nonce", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("request_json", sa.Text(), nullable=False),
        sa.Column("execution_job_id", sa.String(), nullable=True, unique=True),
        sa.Column("next_session_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("residual_id", "action_nonce", name="uq_residual_action_nonce"),
    )
    op.create_index("ix_residual_actions_residual", "residual_action_requests", ["residual_id"])
    op.create_table(
        "negotiation_events",
        sa.Column("event_id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("session_id", "sequence", name="uq_negotiation_event_sequence"),
    )
    op.create_index("ix_negotiation_events_session", "negotiation_events", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_negotiation_events_session", table_name="negotiation_events")
    op.drop_table("negotiation_events")
    op.drop_index("ix_residual_actions_residual", table_name="residual_action_requests")
    op.drop_table("residual_action_requests")
    op.drop_index("ix_residual_positions_agreement", table_name="residual_positions")
    op.drop_table("residual_positions")
    op.drop_index("ix_negotiation_settlements_agreement", table_name="negotiation_settlements")
    op.drop_table("negotiation_settlements")
    op.drop_index("ix_agreement_artifacts_session", table_name="agreement_artifacts")
    op.drop_table("agreement_artifacts")
    op.drop_index("ix_negotiation_acceptances_terms", table_name="negotiation_acceptances")
    op.drop_index("ix_negotiation_acceptances_session", table_name="negotiation_acceptances")
    op.drop_table("negotiation_acceptances")
    op.drop_index("ix_negotiation_proofs_terms", table_name="negotiation_proofs")
    op.drop_index("ix_negotiation_proofs_session", table_name="negotiation_proofs")
    op.drop_table("negotiation_proofs")
    op.drop_index("ix_negotiation_offers_session", table_name="negotiation_offers")
    op.drop_table("negotiation_offers")
    op.drop_index("ix_negotiation_participants_id", table_name="negotiation_participants")
    op.drop_index("ix_negotiation_participants_session", table_name="negotiation_participants")
    op.drop_table("negotiation_participants")
    op.drop_index("ix_negotiation_sessions_status", table_name="negotiation_sessions")
    op.drop_index("ix_negotiation_sessions_tag", table_name="negotiation_sessions")
    op.drop_table("negotiation_sessions")
