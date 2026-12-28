"""Optionally link a support ticket to a payment, preserving existing tickets."""

from alembic import op
import sqlalchemy as sa

revision = "0004_ticket_payment"
down_revision = "0003_demo_bank"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tickets", sa.Column("transaction_id", sa.Uuid, nullable=True))
    op.create_foreign_key("fk_tickets_payment", "tickets", "transactions",
                          ["transaction_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_tickets_payment", "tickets", type_="foreignkey")
    op.drop_column("tickets", "transaction_id")
