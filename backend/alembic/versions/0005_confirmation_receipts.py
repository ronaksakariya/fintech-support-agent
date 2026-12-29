"""Store the result of an approved or declined confirmation."""

import sqlalchemy as sa
from alembic import op

revision = "0005_confirmation_receipts"
down_revision = "0004_ticket_payment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "confirmation_receipts",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("thread_id", sa.String(128), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("approved", sa.Boolean, nullable=False),
        sa.Column("outcome", sa.JSON, nullable=False),
    )
    op.create_index("ix_confirmation_receipts_user_id", "confirmation_receipts", ["user_id"])


def downgrade() -> None:
    op.drop_table("confirmation_receipts")
