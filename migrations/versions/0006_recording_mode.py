"""add isolated recording generation and request idempotency

Revision ID: 0006_recording_mode
Revises: 0005_private_negotiation
Create Date: 2026-08-23
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_recording_mode"
down_revision: Union[str, None] = "0005_private_negotiation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "recording_state",
        sa.Column("slot", sa.String(), primary_key=True),
        sa.Column("generation_id", sa.String(), nullable=False, unique=True),
        sa.Column("profile", sa.String(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "recording_requests",
        sa.Column("request_id", sa.String(), primary_key=True),
        sa.Column("generation_id", sa.String(), nullable=False),
        sa.Column("request_kind", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("request_digest", sa.String(), nullable=False),
        sa.Column("resource_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint(
            "generation_id", "request_kind", "idempotency_key",
            name="uq_recording_request_identity",
        ),
    )
    op.create_index(
        "ix_recording_requests_generation",
        "recording_requests",
        ["generation_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_recording_requests_generation", table_name="recording_requests")
    op.drop_table("recording_requests")
    op.drop_table("recording_state")
