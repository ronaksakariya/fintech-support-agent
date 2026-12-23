"""Allow one open support ticket per conversation thread."""

from alembic import op
from sqlalchemy import text

revision = "0002_open_ticket_per_thread"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_tickets_open_thread",
        "tickets",
        ["thread_id"],
        unique=True,
        postgresql_where=text("status = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("uq_tickets_open_thread", table_name="tickets")
