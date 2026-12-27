"""Categorized bank history and expiring visitor accounts."""

from alembic import op
import sqlalchemy as sa

revision = "0003_demo_bank"
down_revision = "0002_open_ticket_per_thread"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("opening_balance_minor", sa.Integer, nullable=False, server_default="0"))
    op.add_column("users", sa.Column("demo_template_id", sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE")))
    op.add_column("users", sa.Column("demo_anchor", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.create_index("ix_users_expires_at", "users", ["expires_at"])
    for field, size, default in [
        ("category", 40, "Other"),
        ("direction", 6, "debit"),
        ("payment_method", 24, "card"),
        ("transaction_type", 24, "purchase"),
        ("description", 160, ""),
    ]:
        op.add_column("transactions", sa.Column(field, sa.String(size), nullable=False, server_default=default))
    op.create_check_constraint("ck_transactions_direction", "transactions", "direction IN ('debit','credit')")
    op.create_check_constraint("ck_transactions_credit", "transactions", "direction <> 'credit' OR NOT debited")
    op.create_index("ix_transactions_user_created", "transactions", ["user_id", "created_at"])
    # Preserve existing balances. Legacy records were exclusively outbound payments.
    op.execute("""
        UPDATE users u SET opening_balance_minor = u.balance_minor + COALESCE((
            SELECT sum(amount_minor) FROM transactions t
            WHERE t.user_id = u.id AND t.debited AND t.status <> 'reversed'
        ), 0)
    """)


def downgrade() -> None:
    op.drop_index("ix_transactions_user_created", table_name="transactions")
    for constraint in ("ck_transactions_credit", "ck_transactions_direction"):
        op.drop_constraint(constraint, "transactions", type_="check")
    for field in ("description", "transaction_type", "payment_method", "direction", "category"):
        op.drop_column("transactions", field)
    op.drop_index("ix_users_expires_at", table_name="users")
    for field in ("expires_at", "demo_anchor", "demo_template_id", "opening_balance_minor"):
        op.drop_column("users", field)
