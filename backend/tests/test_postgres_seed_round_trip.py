import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import Card, Complaint, PolicyChunk, PolicyDocument, Transaction, User
from app.scripts.seed import reset_database, seed_database


@pytest.mark.asyncio
async def test_seed_reset_seed_round_trip_on_postgres() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL (Compose does this) to run the real-Postgres round-trip.")

    engine = create_async_engine(database_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    anchor = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

    try:
        async with session_factory() as session:
            vector_enabled = await session.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            assert vector_enabled is True

            policy_counts_before = (
                await session.scalar(select(func.count()).select_from(PolicyDocument)),
                await session.scalar(select(func.count()).select_from(PolicyChunk)),
            )

            await seed_database(session, now=anchor)
            first = await _snapshot_from_db(session, anchor)
            await reset_database(session, now=anchor)
            after_reset = await _snapshot_from_db(session, anchor)
            await seed_database(session, now=anchor)
            after_seed_again = await _snapshot_from_db(session, anchor)

            assert first == after_reset == after_seed_again
            assert len(first[0]) == 10
            assert len(first[1]) == 12
            assert 1800 <= len(first[2]) <= 4500
            assert len(first[3]) == 1
            policy_counts_after = (
                await session.scalar(select(func.count()).select_from(PolicyDocument)),
                await session.scalar(select(func.count()).select_from(PolicyChunk)),
            )
            assert policy_counts_after == policy_counts_before
    finally:
        await engine.dispose()


async def _snapshot_from_db(session: AsyncSession, anchor: datetime) -> tuple:
    users = (await session.scalars(select(User).order_by(User.id))).all()
    cards = (await session.scalars(select(Card).order_by(Card.id))).all()
    transactions = (await session.scalars(select(Transaction).order_by(Transaction.id))).all()
    complaints = (await session.scalars(select(Complaint).order_by(Complaint.id))).all()
    return (
        tuple((row.id, row.email, row.balance_minor) for row in users),
        tuple((row.id, row.user_id, row.last4, row.status) for row in cards),
        tuple(
            (
                row.id,
                row.user_id,
                row.card_id,
                row.reference_code,
                row.merchant,
                row.amount_minor,
                row.direction,
                row.category,
                row.payment_method,
                row.transaction_type,
                row.merchant,
                row.status,
                row.debited,
                int((anchor - row.created_at).total_seconds()),
            )
            for row in transactions
        ),
        tuple((row.id, row.transaction_id, row.reason, row.status) for row in complaints),
    )
