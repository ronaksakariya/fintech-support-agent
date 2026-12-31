"""Identify which model produced each policy document's vectors."""

import sqlalchemy as sa
from alembic import op

revision = "0006_policy_embedding_model"
down_revision = "0005_confirmation_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("policy_documents", sa.Column(
        "embedding_model", sa.String(120), nullable=False, server_default="BAAI/bge-m3",
    ))


def downgrade() -> None:
    op.drop_column("policy_documents", "embedding_model")
