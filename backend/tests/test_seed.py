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
    assert all(10 <= len(rows) <= 30 for user_id, rows in tx_by_user.items() if user_id != empty_user.id)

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
