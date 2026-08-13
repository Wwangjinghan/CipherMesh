"""add InnovateX P0 approval and coordinated-intent bindings

Revision ID: 0002_innovatex_p0
Revises: 0001_initial
Create Date: 2026-08-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_innovatex_p0"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("approval_requests") as batch:
        batch.add_column(sa.Column("originating_principal_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("required_approver_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("intent_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("symbol", sa.String(), nullable=True))
        batch.add_column(sa.Column("side", sa.String(), nullable=True))
        batch.add_column(sa.Column("quantity", sa.String(), nullable=True))
        batch.add_column(sa.Column("limit_price", sa.String(), nullable=True))
        batch.add_column(sa.Column("binding_schema_version", sa.String(), nullable=True))

    with op.batch_alter_table("processed_intents") as batch:
        batch.add_column(sa.Column("originating_principal_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("approval_request_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("approval_digest", sa.String(), nullable=True))
        batch.add_column(sa.Column("coordination_batch_id", sa.String(), nullable=True))
        batch.create_index(
            "ix_processed_intents_coordination_batch_id",
            ["coordination_batch_id"], unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("processed_intents") as batch:
        batch.drop_index("ix_processed_intents_coordination_batch_id")
        batch.drop_column("coordination_batch_id")
        batch.drop_column("approval_digest")
        batch.drop_column("approval_request_id")
        batch.drop_column("originating_principal_id")

    with op.batch_alter_table("approval_requests") as batch:
        batch.drop_column("binding_schema_version")
        batch.drop_column("limit_price")
        batch.drop_column("quantity")
        batch.drop_column("side")
        batch.drop_column("symbol")
        batch.drop_column("intent_id")
        batch.drop_column("required_approver_id")
        batch.drop_column("originating_principal_id")
