from datetime import UTC, datetime

from app.models import Base, Card, Complaint, PolicyChunk, PolicyDocument, Transaction, User
from app.scripts.seed import USER_CASES, build_seed_data


def test_seed_scenarios_are_deterministic_and_complete() -> None:
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    users_a, cards_a, tx_a, complaints_a = build_seed_data(now)
    users_b, cards_b, tx_b, complaints_b = build_seed_data(now)

    assert len(users_a) == len(USER_CASES) == 10
    assert all(type(row) is User for row in users_a)
    assert all(type(row) is Card for row in cards_a)
    assert all(type(row) is Transaction for row in tx_a)
    assert all(type(row) is Complaint for row in complaints_a)
    assert {row.id for row in users_a} == {row.id for row in users_b}
    assert {(row.email, row.balance_minor) for row in users_a} == {
        (row.email, row.balance_minor) for row in users_b
    }
    assert {(row.id, row.status, row.last4) for row in cards_a} == {
        (row.id, row.status, row.last4) for row in cards_b
    }

    tx_by_user = {user.id: [row for row in tx_a if row.user_id == user.id] for user in users_a}
    empty_user = next(user for user in users_a if user.email == "demo08@example.test")
    assert len(tx_by_user[empty_user.id]) == 0
    assert all(200 <= len(rows) <= 500 for user_id, rows in tx_by_user.items() if user_id != empty_user.id)

    failed = next(row for row in tx_a if row.status == "failed")
    pending = next(row for row in tx_a if row.status == "pending")
    reversed_tx = next(row for row in tx_a if row.status == "reversed")
    assert failed.debited and (now - failed.created_at).days == 2
    assert not pending.debited and (now - pending.created_at).days == 1
    assert reversed_tx.reversed_at is not None

    duplicate_rows = [row for row in tx_a if row.merchant == "Northwind Market"]
    assert len(duplicate_rows) == 2
    assert duplicate_rows[0].amount_minor == duplicate_rows[1].amount_minor
    assert abs((duplicate_rows[0].created_at - duplicate_rows[1].created_at).total_seconds()) == 120

    same_amounts = [row for row in tx_a if row.merchant == "Corner Store"]
    assert len(same_amounts) == 5
    assert {row.amount_minor for row in same_amounts} == {50_000}
    assert len({row.created_at.date() for row in same_amounts}) == 5
    assert len(complaints_a) == 1 and complaints_a[0].status == "open"
    assert [(row.id, row.reason, row.status) for row in complaints_a] == [
        (row.id, row.reason, row.status) for row in complaints_b
    ]

    # Compare scenario facts and relative days, not run-specific absolute timestamps.
    def normalized(rows: list[Transaction]) -> set[tuple[str, int, str, int]]:
        return {
            (row.reference_code, row.amount_minor, row.status, (now - row.created_at).days)
            for row in rows
        }

    assert normalized(tx_a) == normalized(tx_b)
    assert len(cards_a) >= len(users_a)
    assert sum(card.status == "blocked" for card in cards_a) == 1
    active_by_user: dict[object, int] = {}
    for card in cards_a:
        if card.status == "active":
            active_by_user[card.user_id] = active_by_user.get(card.user_id, 0) + 1
    two_active_user_id = next(user.id for user in users_a if user.email == "demo06@example.test")
    assert active_by_user[two_active_user_id] == 2
    assert PolicyDocument.__tablename__ == "policy_documents"
    assert PolicyChunk.__tablename__ == "policy_chunks"
    hnsw = next(index for index in Base.metadata.tables["policy_chunks"].indexes if index.name == "ix_policy_chunks_embedding_hnsw")
    assert hnsw.dialect_options["postgresql"]["using"] == "hnsw"
    assert hnsw.dialect_options["postgresql"]["ops"] == {"embedding": "vector_cosine_ops"}


def test_profiles_reconcile_and_cover_the_year():
    anchor = datetime(2028, 2, 29, 12, tzinfo=UTC)
    users, cards, rows, complaints = build_seed_data(anchor)
    assert len({row.reference_code for row in rows}) == len(rows)
    assert len({row.category for row in rows if row.transaction_type == "purchase"}) >= 15
    assert {row.payment_method for row in rows} == {"card", "ATM", "UPI", "bank_transfer"}
    for user in users:
        history = [row for row in rows if row.user_id == user.id]
        balance = user.opening_balance_minor
        for row in history:
            assert user.created_at <= row.created_at <= anchor
            assert row.category and row.description
            assert row.merchant not in ("", "Merchant 1")
            if row.payment_method in ("card", "ATM"):
                card = next(c for c in cards if c.id == row.card_id)
                assert card.user_id == user.id
                assert card.blocked_at is None or card.blocked_at > row.created_at
            else:
                assert row.card_id is None
            if row.direction == "credit":
                assert not row.debited
                balance += row.amount_minor
            elif row.debited and row.reversed_at is None:
                balance -= row.amount_minor
        assert user.balance_minor == balance
        if history:
            assert (anchor - min(r.created_at for r in history)).days >= 365
            assert sum(r.category == "Subscriptions" for r in history) == 12
            assert sum(r.category == "Rent" for r in history) == 12
            assert any(r.transaction_type == "refund" for r in history)
    assert any(r.user_id == users[9].id and r.amount_minor == 8200000 for r in rows)
    assert any(r.user_id == users[6].id and r.id == complaints[0].transaction_id for r in rows)
