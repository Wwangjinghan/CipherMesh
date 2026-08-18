"""add P1-A signed approval and key binding records

Revision ID: 0003_p1a_signed
Revises: 0002_innovatex_p0
Create Date: 2026-08-18
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_p1a_signed"
down_revision: Union[str, None] = "0002_innovatex_p0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("approval_requests") as batch:
        batch.add_column(sa.Column("agent_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("intent_version", sa.String(), nullable=True))
        batch.add_column(sa.Column("policy_version", sa.String(), nullable=True))
        batch.add_column(sa.Column("constraint_digest", sa.String(), nullable=True))
        batch.add_column(sa.Column("signature_mode", sa.String(), nullable=True))
        batch.add_column(sa.Column("canonical_intent_version", sa.String(), nullable=True))
        batch.add_column(sa.Column("intent_commitment_scheme", sa.String(), nullable=True))
        batch.add_column(sa.Column("intent_commitment", sa.String(), nullable=True))
        batch.add_column(sa.Column("commitment_salt", sa.String(), nullable=True))
        batch.add_column(sa.Column("signature_domain", sa.Text(), nullable=True))
        batch.add_column(sa.Column("authorization_nonce", sa.String(), nullable=True))
        batch.add_column(sa.Column("signature_deadline", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("signature_scheme", sa.String(), nullable=True))
        batch.add_column(sa.Column("expected_signer_address", sa.String(), nullable=True))
        batch.add_column(sa.Column("expected_key_version", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("verified_signer_address", sa.String(), nullable=True))
        batch.add_column(sa.Column("signature_value", sa.Text(), nullable=True))
        batch.add_column(sa.Column("signature_digest", sa.String(), nullable=True))
        batch.add_column(sa.Column("signature_verified_at", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("nonce_consumed_at", sa.BigInteger(), nullable=True))

    op.execute(
        "UPDATE approval_requests SET signature_mode='DISABLED', "
        "agent_id='supervisor-agent', intent_version='1.0', "
        "policy_version='risk-v1', constraint_digest='' "
        "WHERE signature_mode IS NULL"
    )

    with op.batch_alter_table("approval_requests") as batch:
        batch.alter_column("signature_mode", existing_type=sa.String(), nullable=False)
        batch.create_unique_constraint(
            "uq_approval_authorization_nonce",
            ["signature_domain", "expected_signer_address", "authorization_nonce"],
        )
        batch.create_unique_constraint(
            "uq_approval_consumed_nonce",
            ["signature_domain", "verified_signer_address", "authorization_nonce"],
        )
        batch.create_check_constraint(
            "ck_approval_signed_fields",
            "signature_mode = 'DISABLED' OR ("
            "signature_mode = 'EIP712_V1' AND canonical_intent_version IS NOT NULL "
            "AND intent_commitment_scheme IS NOT NULL AND intent_commitment IS NOT NULL "
            "AND commitment_salt IS NOT NULL AND signature_domain IS NOT NULL "
            "AND authorization_nonce IS NOT NULL AND signature_deadline IS NOT NULL "
            "AND signature_scheme IS NOT NULL AND expected_signer_address IS NOT NULL "
            "AND expected_key_version IS NOT NULL)",
        )

    op.create_table(
        "approver_key_bindings",
        sa.Column("binding_id", sa.String(), primary_key=True),
        sa.Column("approver_id", sa.String(), nullable=False),
        sa.Column("signature_scheme", sa.String(), nullable=False),
        sa.Column("signer_address", sa.String(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("deployment_domain", sa.String(), nullable=False),
        sa.Column("environment", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("active_slot", sa.String(), nullable=True),
        sa.Column("valid_from", sa.BigInteger(), nullable=False),
        sa.Column("valid_until", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("revoked_at", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint(
            "approver_id", "deployment_domain", "environment", "key_version",
            name="uq_approver_key_version",
        ),
        sa.UniqueConstraint(
            "approver_id", "deployment_domain", "environment", "active_slot",
            name="uq_approver_active_key",
        ),
    )
    op.create_index(
        "ix_approver_key_bindings_approver_id",
        "approver_key_bindings", ["approver_id"], unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_approver_key_bindings_approver_id",
        table_name="approver_key_bindings",
    )
    op.drop_table("approver_key_bindings")

    with op.batch_alter_table("approval_requests") as batch:
        batch.drop_constraint("ck_approval_signed_fields", type_="check")
        batch.drop_constraint("uq_approval_consumed_nonce", type_="unique")
        batch.drop_constraint("uq_approval_authorization_nonce", type_="unique")
        for column in [
            "nonce_consumed_at", "signature_verified_at", "signature_digest",
            "signature_value", "verified_signer_address", "expected_key_version",
            "expected_signer_address", "signature_scheme", "signature_deadline",
            "authorization_nonce", "signature_domain", "commitment_salt",
            "intent_commitment", "intent_commitment_scheme",
            "canonical_intent_version", "signature_mode", "constraint_digest",
            "policy_version", "intent_version", "agent_id",
        ]:
            batch.drop_column(column)
