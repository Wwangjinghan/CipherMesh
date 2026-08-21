"""add durable Sepolia test-asset settlement outbox

Revision ID: 0004_testnet_settlement
Revises: 0003_p1a_signed
Create Date: 2026-08-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_testnet_settlement"
down_revision: Union[str, None] = "0003_p1a_signed"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "onchain_settlement_jobs",
        sa.Column("onchain_job_id", sa.String(), primary_key=True),
        sa.Column("settlement_id", sa.String(), nullable=False),
        sa.Column("trace_id", sa.String(), nullable=False),
        sa.Column("chain_id", sa.BigInteger(), nullable=False),
        sa.Column("network", sa.String(), nullable=False),
        sa.Column("contract_address", sa.String(), nullable=False),
        sa.Column("plan_digest", sa.String(), nullable=False),
        sa.Column("plan_json", sa.Text(), nullable=False),
        sa.Column("buyer_address", sa.String(), nullable=False),
        sa.Column("seller_address", sa.String(), nullable=False),
        sa.Column("buyer_signature", sa.Text(), nullable=True),
        sa.Column("seller_signature", sa.Text(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.BigInteger(), nullable=False),
        sa.Column("claimed_by", sa.String(), nullable=True),
        sa.Column("claim_expires_at", sa.BigInteger(), nullable=True),
        sa.Column("tx_hash", sa.String(), nullable=True),
        sa.Column("tx_nonce", sa.BigInteger(), nullable=True),
        sa.Column("last_error_code", sa.String(), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("submitted_at", sa.BigInteger(), nullable=True),
        sa.Column("confirmed_at", sa.BigInteger(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("plan_digest", name="uq_onchain_plan_digest"),
        sa.UniqueConstraint("tx_hash", name="uq_onchain_tx_hash"),
        sa.UniqueConstraint(
            "chain_id", "contract_address", "settlement_id", "plan_digest",
            name="uq_onchain_settlement_identity",
        ),
    )
    op.create_index("ix_onchain_jobs_settlement", "onchain_settlement_jobs", ["settlement_id"])
    op.create_index("ix_onchain_jobs_trace", "onchain_settlement_jobs", ["trace_id"])
    op.create_index("ix_onchain_jobs_status", "onchain_settlement_jobs", ["status"])
    op.create_table(
        "onchain_settlement_attempts",
        sa.Column("attempt_id", sa.String(), primary_key=True),
        sa.Column("onchain_job_id", sa.String(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.BigInteger(), nullable=False),
        sa.Column("completed_at", sa.BigInteger(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("retryable", sa.Boolean(), nullable=False),
        sa.Column("tx_hash", sa.String(), nullable=True),
        sa.Column("error_code", sa.String(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_onchain_attempt_job", "onchain_settlement_attempts", ["onchain_job_id"])
    op.create_table(
        "onchain_settlement_receipts",
        sa.Column("receipt_id", sa.String(), primary_key=True),
        sa.Column("onchain_job_id", sa.String(), nullable=False),
        sa.Column("tx_hash", sa.String(), nullable=False),
        sa.Column("chain_id", sa.BigInteger(), nullable=False),
        sa.Column("block_number", sa.BigInteger(), nullable=False),
        sa.Column("block_timestamp", sa.BigInteger(), nullable=False),
        sa.Column("confirmations", sa.Integer(), nullable=False),
        sa.Column("event_log_index", sa.Integer(), nullable=False),
        sa.Column("event_json", sa.Text(), nullable=False),
        sa.Column("balance_deltas_json", sa.Text(), nullable=False),
        sa.Column("plan_digest", sa.String(), nullable=False),
        sa.Column("reconciled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("onchain_job_id", name="uq_onchain_receipt_job"),
        sa.UniqueConstraint("tx_hash", name="uq_onchain_receipt_tx"),
    )
    op.create_index("ix_onchain_receipt_job", "onchain_settlement_receipts", ["onchain_job_id"])


def downgrade() -> None:
    op.drop_index("ix_onchain_receipt_job", table_name="onchain_settlement_receipts")
    op.drop_table("onchain_settlement_receipts")
    op.drop_index("ix_onchain_attempt_job", table_name="onchain_settlement_attempts")
    op.drop_table("onchain_settlement_attempts")
    op.drop_index("ix_onchain_jobs_status", table_name="onchain_settlement_jobs")
    op.drop_index("ix_onchain_jobs_trace", table_name="onchain_settlement_jobs")
    op.drop_index("ix_onchain_jobs_settlement", table_name="onchain_settlement_jobs")
    op.drop_table("onchain_settlement_jobs")
