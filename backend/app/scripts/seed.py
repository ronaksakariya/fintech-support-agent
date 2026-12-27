from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.demo_bank import USER_CASES, build_account, stable_id as stable_id
from app.models import Card, Complaint, Transaction, User


def build_seed_data(now: datetime | None = None) -> tuple[list[User], list[Card], list[Transaction], list[Complaint]]:
    anchor = now or datetime.now(UTC)
    accounts = [build_account(case, anchor) for case in USER_CASES]
    return (
        [user for user, *_ in accounts],
        [card for _, cards, _, _ in accounts for card in cards],
        [row for _, _, rows, _ in accounts for row in rows],
        [issue for _, _, _, issues in accounts for issue in issues],
    )


async def clear_bank_data(session: AsyncSession, include_policies: bool = False) -> None:
    await session.execute(
        text("TRUNCATE TABLE audit_log, tickets, complaints, transactions, cards, users RESTART IDENTITY CASCADE")
    )
    if include_policies:
        await session.execute(text("TRUNCATE TABLE policy_chunks, policy_documents RESTART IDENTITY CASCADE"))


async def _insert_seed_data(session: AsyncSession, now: datetime | None = None) -> None:
    users, cards, transactions, complaints = build_seed_data(now)
    session.add_all(users)
    await session.flush()
    session.add_all(cards)
    await session.flush()
    session.add_all(transactions)
    await session.flush()
    session.add_all(complaints)
    await session.commit()


async def seed_database(session: AsyncSession, now: datetime | None = None) -> None:
    await clear_bank_data(session)
    await _insert_seed_data(session, now)


async def reset_database(
    session: AsyncSession,
    include_policies: bool = False,
    now: datetime | None = None,
) -> None:
    await clear_bank_data(session, include_policies=include_policies)
    await _insert_seed_data(session, now)


async def main() -> None:
    async with SessionLocal() as session:
        await seed_database(session)
    print("Seeded 10 demo users, 9 populated histories, and the Spec 1 scenarios.")


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
