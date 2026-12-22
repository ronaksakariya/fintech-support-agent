from datetime import UTC, datetime, timedelta
from random import Random
from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Card, Complaint, Transaction, User

USER_CASES = (
    "failed_debited",
    "pending",
    "duplicate_charge",
    "already_reversed",
    "blocked_card",
    "two_active_cards",
    "open_complaint",
    "empty_history",
    "same_amount",
    "general",
)


def stable_id(label: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"fintech-support-agent:{label}")


def build_seed_data(now: datetime | None = None) -> tuple[list[User], list[Card], list[Transaction], list[Complaint]]:
    """Build fixed-ID records with dates relative to one supplied UTC instant."""
    reference_time = now or datetime.now(UTC)
    if reference_time.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    rng = Random(20261222)
    users: list[User] = []
    cards: list[Card] = []
    transactions: list[Transaction] = []
    complaints: list[Complaint] = []
    card_ids: dict[str, list[UUID]] = {}

    for index, case in enumerate(USER_CASES, start=1):
        user_id = stable_id(f"user:{case}")
        users.append(
            User(
                id=user_id,
                name=f"Demo Customer {index:02d}",
                email=f"demo{index:02d}@example.test",
                balance_minor=100_000 + 2_500 * index,
                created_at=reference_time - timedelta(days=180),
            )
        )
        if case == "empty_history":
            card_count = 1
        elif case in {"blocked_card", "two_active_cards"}:
            card_count = 2
        else:
            card_count = 1

        card_ids[case] = []
        for card_index in range(1, card_count + 1):
            card_id = stable_id(f"card:{case}:{card_index}")
            card_ids[case].append(card_id)
            is_blocked = case == "blocked_card" and card_index == 1
            cards.append(
                Card(
                    id=card_id,
                    user_id=user_id,
                    last4=f"{4100 + index * 10 + card_index:04d}",
                    network="Visa" if card_index == 1 else "Mastercard",
                    status="blocked" if is_blocked else "active",
                    blocked_at=reference_time - timedelta(days=3) if is_blocked else None,
                )
            )

    populated_cases = [case for case in USER_CASES if case != "empty_history"]

    def add_transaction(
        case: str,
        code: str,
        *,
        merchant: str,
        amount_minor: int,
        status: str = "success",
        debited: bool = True,
        day_offset: int = 5,
        minute_offset: int = 0,
        reversed_at: datetime | None = None,
    ) -> Transaction:
        row = Transaction(
            id=stable_id(f"transaction:{case}:{code}"),
            user_id=stable_id(f"user:{case}"),
            card_id=card_ids[case][0],
            reference_code=f"TX-{case.upper()}-{code.upper()}",
            merchant=merchant,
            amount_minor=amount_minor,
            currency="INR",
            status=status,
            debited=debited,
            created_at=reference_time - timedelta(days=day_offset, minutes=minute_offset),
            reversed_at=reversed_at,
        )
        transactions.append(row)
        return row

    for case in populated_cases:
        special_count = 0
        if case == "failed_debited":
            add_transaction(case, "failed", merchant="Metro Foods", amount_minor=129900, status="failed", debited=True, day_offset=2)
            special_count = 1
        elif case == "pending":
            add_transaction(case, "pending", merchant="City Books", amount_minor=84900, status="pending", debited=False, day_offset=1)
            special_count = 1
        elif case == "duplicate_charge":
            add_transaction(case, "duplicate-a", merchant="Northwind Market", amount_minor=275000, day_offset=4, minute_offset=8)
            add_transaction(case, "duplicate-b", merchant="Northwind Market", amount_minor=275000, day_offset=4, minute_offset=10)
            special_count = 2
        elif case == "already_reversed":
            reversed_time = reference_time - timedelta(days=7)
            add_transaction(case, "reversed", merchant="Green Cab", amount_minor=63000, status="reversed", day_offset=8, reversed_at=reversed_time)
            special_count = 1

        remaining_count = 10 - special_count
        for index in range(remaining_count):
            merchant = "Corner Store" if case == "same_amount" and index < 5 else f"Merchant {index % 6 + 1}"
            amount = 50000 if case == "same_amount" and index < 5 else rng.randrange(1200, 450_001, 100)
            day_offset = index + 2 if case == "same_amount" and index < 5 else rng.randint(3, 75)
            add_transaction(case, f"base-{index + 1:02d}", merchant=merchant, amount_minor=amount, day_offset=day_offset)

    open_case = "open_complaint"
    complaint_transaction = next(row for row in transactions if row.user_id == stable_id(f"user:{open_case}"))
    complaints.append(
        Complaint(
            id=stable_id(f"complaint:{open_case}"),
            user_id=stable_id(f"user:{open_case}"),
            transaction_id=complaint_transaction.id,
            reason="Customer reports an unrecognized purchase.",
            status="open",
            created_at=reference_time - timedelta(days=1),
        )
    )
    return users, cards, transactions, complaints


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
