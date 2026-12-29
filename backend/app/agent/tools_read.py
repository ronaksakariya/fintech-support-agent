import json
from datetime import UTC, date, datetime, time
from typing import Annotated, Literal
from uuid import UUID

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field
from sqlalchemy import select

from app.agent.financials import (
    Filters, Grouping, Order, Period, Status, compare, match_key, percentage, spending, stats, summary,
)
from app.agent.investigation import InvestigationKind, MAX_FINDINGS_PER_KIND, investigate
from app.db import SessionLocal
from app.models import Card, Complaint, Ticket, Transaction, User
from app.rag.retrieve import retrieve_policies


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


async def history(user_id: UUID, filters: Filters, period: Period = (None, None),
                  order: Order = "newest", limit: int | None = None, card_id: UUID | None = None) -> list[Transaction]:
    t = Transaction
    query = select(t).where(t.user_id == user_id)
    if card_id is not None:
        query = query.where(t.card_id == card_id)
    start, end = period
    if start:
        query = query.where(t.created_at >= datetime.combine(start, time.min, UTC))
    if end:
        query = query.where(t.created_at <= datetime.combine(end, time.max, UTC))
    for key in ("direction", "transaction_type", "status", "debited"):
        if (value := getattr(filters, key)) is not None:
            query = query.where(getattr(t, key) == value)
    if filters.min_minor is not None:
        query = query.where(t.amount_minor >= filters.min_minor)
    if filters.max_minor is not None:
        query = query.where(t.amount_minor <= filters.max_minor)
    if filters.methods:
        query = query.where(t.payment_method.in_(filters.methods))
    if filters.categories:
        query = query.where(t.category.in_(filters.categories))
    if filters.exclude_categories:
        query = query.where(t.category.not_in(filters.exclude_categories))
    # Normalize the small demo merchant set in Python to handle Unicode spaces and accents.
    merchants = {match_key(name) for name in filters.merchants}
    primary = {"newest": t.created_at.desc(), "oldest": t.created_at,
               "highest": t.amount_minor.desc(), "lowest": t.amount_minor}[order]
    secondary = (t.created_at.desc(),) if order in ("highest", "lowest") else ()
    query = query.order_by(primary, *secondary, t.id)
    if limit is not None and not merchants:
        query = query.limit(limit)
    async with SessionLocal() as session:
        rows = list((await session.scalars(query)).all())
    if merchants:
        rows = [r for r in rows if match_key(r.merchant) in merchants]
    return rows[:limit]


async def transactions_for_user(
    user_id: UUID,
    *,
    amount_minor: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: Status | None = None,
    limit: int = 10,
) -> list[Transaction]:
    filters = Filters(min_minor=amount_minor, max_minor=amount_minor, status=status)
    return await history(user_id, filters, (date_from, date_to), limit=min(max(limit, 1), 10))


def payment_match(identifier: UUID | str):
    value = str(identifier)
    if value.upper().startswith("TX-"):
        return Transaction.reference_code == value.upper()
    return Transaction.id == UUID(value)


async def transaction_for_user(user_id: UUID, transaction_id: UUID | str) -> Transaction | None:
    statement = select(Transaction).where(payment_match(transaction_id), Transaction.user_id == user_id)
    async with SessionLocal() as session:
        return await session.scalar(statement)


async def cards_for_user(user_id: UUID) -> list[Card]:
    statement = select(Card).where(Card.user_id == user_id).order_by(Card.id)
    async with SessionLocal() as session:
        return list((await session.scalars(statement)).all())


@tool
async def search_policies(query: str, *, section_title: str | None = None) -> str:
    """Search current company policies and return excerpts with citation details."""
    results = await retrieve_policies(query)
    if section_title is not None:
        results = [result for result in results if result.section_title == section_title]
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
    *, runtime: ToolRuntime, filters: Filters | None = None,
    amount_minor: int | None = None, status: Status | None = None,
    date_from: date | None = None, date_to: date | None = None,
    page: Annotated[int, Field(ge=1)] = 1, limit: Annotated[int, Field(ge=1, le=10)] = 10,
    order: Order = "newest", card_selector: str | None = None,
) -> str:
    """List a page of matching transactions and full-match statistics in paise."""
    scope = (filters or Filters()).model_dump()
    if amount_minor is not None:
        scope.update(min_minor=amount_minor, max_minor=amount_minor)
    if status is not None:
        scope["status"] = status
    owner = _runtime_user_id(runtime)
    card_id = None
    if card_selector:
        cards = [card for card in await cards_for_user(owner)
                 if card_selector.casefold() in (card.last4, card.network.casefold())]
        if len(cards) != 1:
            message = ("Please choose a card by its last four digits." if cards else
                       "I couldn’t find that card on this account.")
            return json.dumps(dict(page=page, limit=limit, stats=stats([]), transactions=[], card_error=message))
        card_id = cards[0].id
    rows = await history(owner, Filters(**scope), (date_from, date_to), order, card_id=card_id)
    start = (page - 1) * limit
    return json.dumps(dict(page=page, limit=limit, stats=stats(rows),
                           transactions=[_transaction_data(row) for row in rows[start:start + limit]]))


@tool
async def get_account_balance(*, runtime: ToolRuntime) -> str:
    """Get the signed-in customer's current account balance in paise."""
    async with SessionLocal() as session:
        amount = await session.scalar(select(User.balance_minor).where(User.id == _runtime_user_id(runtime)))
    if amount is None:
        raise ValueError("Account unavailable")
    return json.dumps({"balance_minor": amount})


@tool
async def get_financial_summary(*, runtime: ToolRuntime, date_from: date | None = None,
                                date_to: date | None = None) -> str:
    """Get cash flow by posting date, including reversals of earlier payments."""
    rows = await history(_runtime_user_id(runtime), Filters())
    return json.dumps(summary(rows, (date_from, date_to)))


@tool
async def analyze_spending(*, runtime: ToolRuntime, filters: Filters | None = None,
                           date_from: date | None = None, date_to: date | None = None,
                           group_by: Grouping | None = None, top: int | None = None,
                           income_share: bool = False) -> str:
    """Compute completed purchases before refunds, shares and group statistics in paise."""
    user_id, period = _runtime_user_id(runtime), (date_from, date_to)
    scope = filters or Filters()
    data = spending(await history(user_id, scope, period), period, group_by, scope, top)
    if income_share or scope != Filters():
        totals = summary(await history(user_id, Filters(), period), period)
        data["spending_share"] = percentage(data["total"]["total"], totals["purchases"])
        if income_share:
            data["income"] = totals["income"]
            data["income_share"] = percentage(data["total"]["total"], totals["income"])
    return json.dumps(data)


@tool
async def compare_periods(*, runtime: ToolRuntime, earlier: Period, later: Period,
                          filters: Filters | None = None, group_by: Grouping | None = None) -> str:
    """Compare cash flows or scoped purchase spending for two inclusive UTC periods."""
    rows = await history(_runtime_user_id(runtime), filters or Filters())
    return json.dumps({"changes": compare(rows, earlier, later, filters, group_by)})


@tool
async def investigate_transactions(*, runtime: ToolRuntime, kind: InvestigationKind = "both",
                                   date_from: date | None = None, date_to: date | None = None,
                                   filters: Filters | None = None) -> str:
    """Review scoped purchases for suspected duplicate pairs and unusual category spending."""
    owner = _runtime_user_id(runtime)
    rows = await history(owner, Filters(), (None, date_to))
    scope = filters or Filters()
    if scope == Filters():
        candidates = {r.id for r in rows if date_from is None or r.created_at.astimezone(UTC).date() >= date_from}
    else:
        candidates = {r.id for r in await history(owner, scope, (date_from, date_to))}
    result = investigate(rows, candidates, kind)
    selected = {}

    def number(row):
        if row.id not in selected:
            selected[row.id] = (len(selected) + 1, _transaction_data(row))
        return selected[row.id][0]

    pairs = result["pairs"]
    outliers = result["outliers"]
    limit = MAX_FINDINGS_PER_KIND
    groups = [[number(left), number(right)] for left, right in reversed(pairs[-limit:])]
    unusual = [dict(row=number(row), prior=count, low=low, high=high)
               for row, count, low, high in reversed(outliers[-limit:])]
    return json.dumps(dict(kind=kind, checked=result["checked"], insufficient=result["insufficient"],
                           pair_count=len(pairs), unusual_count=len(outliers), pairs=groups, unusual=unusual,
                           transactions=[item for _, item in selected.values()]))


@tool
async def get_transaction(transaction_id: UUID | str, *, runtime: ToolRuntime) -> str:
    """Look up an owned payment by UUID or by its exact TX reference."""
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


ComplaintStatus = Literal["open", "resolved"]
TicketStatus = Literal["open", "closed"]


@tool
async def list_complaints(
    *, runtime: ToolRuntime, status: ComplaintStatus | None = None,
    merchants: list[str] | None = None, transaction_id: UUID | str | None = None,
    date_from: date | None = None, date_to: date | None = None,
    page: Annotated[int, Field(ge=1)] = 1, limit: Annotated[int, Field(ge=1, le=10)] = 10,
) -> str:
    """List the signed-in customer's complaints newest first, with payment details."""
    owner = _runtime_user_id(runtime)
    query = case_query("complaint", owner).order_by(Complaint.created_at.desc(), Complaint.id)
    if status:
        query = query.where(Complaint.status == status)
    if transaction_id:
        query = query.where(payment_match(transaction_id))
    if date_from:
        query = query.where(Complaint.created_at >= datetime.combine(date_from, time.min, UTC))
    if date_to:
        query = query.where(Complaint.created_at <= datetime.combine(date_to, time.max, UTC))
    async with SessionLocal() as session:
        rows = (await session.execute(query)).all()
    if merchants:
        keys = {match_key(m) for m in merchants}
        rows = [r for r in rows if match_key(r.merchant) in keys]
    start = (page - 1) * limit
    return json.dumps(dict(count=len(rows), complaints=[case_data(row) for row in rows[start:start + limit]]))


def case_query(kind: str, owner: UUID):
    case = Complaint if kind == "complaint" else Ticket
    query = (select(case.id, case.created_at, case.status, Transaction.id.label("transaction_id"),
                    Transaction.merchant, Transaction.amount_minor, Transaction.reference_code,
                    Transaction.status.label("payment_status"), Transaction.debited)
             .outerjoin(Transaction, (Transaction.id == case.transaction_id) & (Transaction.user_id == owner))
             .where(case.user_id == owner))
    return query.where(Transaction.id.is_not(None)) if kind == "complaint" else query


def case_data(row) -> dict:
    result = dict(reference=str(row.id), raised_at=row.created_at.astimezone(UTC).isoformat(), status=row.status)
    if row.transaction_id:
        result.update(transaction_id=str(row.transaction_id), merchant=row.merchant, amount_minor=row.amount_minor,
                      payment_reference=row.reference_code, payment_status=row.payment_status, debited=row.debited)
    return result


@tool
async def list_tickets(
    *, runtime: ToolRuntime, status: TicketStatus | None = None,
    page: Annotated[int, Field(ge=1)] = 1, limit: Annotated[int, Field(ge=1, le=10)] = 10,
) -> str:
    """List only this visitor’s support tickets across conversations, newest first."""
    query = case_query("ticket", _runtime_user_id(runtime)).order_by(Ticket.created_at.desc(), Ticket.id)
    if status:
        query = query.where(Ticket.status == status)
    async with SessionLocal() as session:
        rows = (await session.execute(query)).all()
    start = (page - 1) * limit
    return json.dumps(dict(count=len(rows), tickets=[case_data(row) for row in rows[start:start + limit]]))


@tool
async def get_case_status(kind: Literal["complaint", "ticket"], record_id: UUID, *, runtime: ToolRuntime) -> str:
    """Check an owned case from this visitor's history, including previous chats."""
    case = Complaint if kind == "complaint" else Ticket
    query = case_query(kind, _runtime_user_id(runtime)).where(case.id == record_id)
    async with SessionLocal() as session:
        row = (await session.execute(query)).one_or_none()
    return json.dumps(dict(found=row is not None, kind=kind, **(case_data(row) if row else {})))


READ_TOOLS = (investigate_transactions, get_case_status, list_tickets, search_policies, list_transactions, get_transaction, list_cards, list_complaints,
              get_account_balance, get_financial_summary, analyze_spending, compare_periods)
