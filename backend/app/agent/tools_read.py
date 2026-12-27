import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Card, Transaction
from app.rag.retrieve import retrieve_policies

TransactionStatus = Literal["success", "failed", "pending", "reversed"]


def _runtime_user_id(runtime: ToolRuntime) -> UUID:
    raw_user_id = runtime.config.get("configurable", {}).get("user_id")
    try:
        return UUID(str(raw_user_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("A valid user_id is required in graph runtime config.") from exc


def _transaction_data(row: Transaction) -> dict[str, object]:
    return {
        "transaction_id": str(row.id),
        "reference_code": row.reference_code,
        "merchant": row.merchant,
        "direction": row.direction,
        "category": row.category,
        "transaction_type": row.transaction_type,
        "payment_method": row.payment_method,
        "description": row.description,
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "status": row.status,
        "debited": row.debited,
        "created_at": row.created_at.isoformat(),
        "reversed_at": row.reversed_at.isoformat() if row.reversed_at else None,
    }


async def transactions_for_user(
    user_id: UUID,
    *,
    amount_minor: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: TransactionStatus | None = None,
    limit: int = 10,
) -> list[Transaction]:
    bounded_limit = min(max(limit, 1), 10)
    statement = select(Transaction).where(Transaction.user_id == user_id)
    if amount_minor is not None:
        statement = statement.where(Transaction.amount_minor == amount_minor)
    if date_from is not None:
        start = datetime.combine(date_from, time.min, tzinfo=UTC)
        statement = statement.where(Transaction.created_at >= start)
    if date_to is not None:
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
        statement = statement.where(Transaction.created_at < end)
    if status is not None:
        statement = statement.where(Transaction.status == status)
    statement = statement.order_by(Transaction.created_at.desc(), Transaction.id).limit(bounded_limit)

    async with SessionLocal() as session:
        return list((await session.scalars(statement)).all())


async def transaction_for_user(user_id: UUID, transaction_id: UUID) -> Transaction | None:
    statement = select(Transaction).where(
        Transaction.id == transaction_id,
        Transaction.user_id == user_id,
    )
    async with SessionLocal() as session:
        return await session.scalar(statement)


async def cards_for_user(user_id: UUID) -> list[Card]:
    statement = select(Card).where(Card.user_id == user_id).order_by(Card.id)
    async with SessionLocal() as session:
        return list((await session.scalars(statement)).all())


@tool
async def search_policies(query: str) -> str:
    """Search current company policies and return excerpts with citation details."""
    results = await retrieve_policies(query)
    return json.dumps(
        {
            "results": [
                {
                    "document_title": result.document_title,
                    "section_title": result.section_title,
                    "chunk_id": str(result.chunk_id),
                    "similarity": round(result.similarity, 4),
                    "content": result.content,
                }
                for result in results
            ]
        },
        ensure_ascii=False,
    )


@tool
async def list_transactions(
    amount_minor: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: TransactionStatus | None = None,
    limit: int = 10,
    *,
    runtime: ToolRuntime,
) -> str:
    """List at most 10 newest matching transactions, filtered by amount in paise, date, or status."""
    user_id = _runtime_user_id(runtime)
    rows = await transactions_for_user(
        user_id,
        amount_minor=amount_minor,
        date_from=date_from,
        date_to=date_to,
        status=status,
        limit=limit,
    )
    return json.dumps({"transactions": [_transaction_data(row) for row in rows]})


@tool
async def get_transaction(transaction_id: UUID, *, runtime: ToolRuntime) -> str:
    """Get one transaction by ID if it belongs to the logged-in user."""
    user_id = _runtime_user_id(runtime)
    row = await transaction_for_user(user_id, transaction_id)
    if row is None:
        return json.dumps({"found": False, "message": "Transaction not found for this account."})
    return json.dumps({"found": True, "transaction": _transaction_data(row)})


@tool
async def list_cards(*, runtime: ToolRuntime) -> str:
    """List the logged-in user's cards with only their last four digits, network, and status."""
    user_id = _runtime_user_id(runtime)
    rows = await cards_for_user(user_id)
    return json.dumps(
        {
            "cards": [
                {
                    "card_id": str(row.id),
                    "last4": row.last4,
                    "network": row.network,
                    "status": row.status,
                }
                for row in rows
            ]
        }
    )


READ_TOOLS = (search_policies, list_transactions, get_transaction, list_cards)
