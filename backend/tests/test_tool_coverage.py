"""Tool coverage across chats, with real database reads and scripted model decisions."""
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from app.agent.graph import build_graph, graph_run_config
from app.agent.guards import execute_action
from app.agent.privacy import hide_references, mask_sensitive_text
from app.models import Card, Complaint, Ticket, Transaction

FAILED = dict(tasks=["list_transactions"], filters={"status": "failed", "debited": True})
STATUS = dict(tasks=["get_case_status"], reference="ticket")


def test_long_digit_sequences_in_references_do_not_hide_or_expose_card_numbers():
    ref = "61d31d9f-64cd-4333-9896-34236f1c42d8"
    code = "TX-123456789012345abcdefabc"
    masked = mask_sensitive_text(f"{ref} and {code} or 4111 1111 1111 1111")
    assert masked == f"{ref} and {code} or [CARD NUMBER REDACTED]"
    assert hide_references(masked) == "[reference] and [payment reference] or [CARD NUMBER REDACTED]"


def answer(result):
    return result["messages"][-1].content


def new_chat(uid, model):
    graph = build_graph(InMemorySaver(), model=model)
    config = graph_run_config(user_id=str(uid), thread_id=str(uuid4()))

    async def turn(text):
        return await graph.ainvoke({"messages": [HumanMessage(content=text)]}, config)

    return turn


@pytest.mark.parametrize("reference", [None, "ticket", "transaction"])
async def test_reported_ticket_and_pagination_transcript(conversation, planner_model, reference):
    model = planner_model(FAILED, dict(tasks=["create_ticket"], reference=reference),
                          "list_complaints", "list_transactions",
                          "list_tickets", "list_transactions")
    turn, db, uid = await conversation(model)
    payment = (await turn("my failed debit"))["selection"][0]["id"]
    pending = await turn("raise a tickrt for it")
    message = pending["__interrupt__"][0].value["confirmation"]
    assert "Metro Foods" in message and "1,299" in message and "debited" in message.lower()
    ref = answer(await turn(True)).split("Reference ")[1]
    async with db() as session:
        assert (await session.get(Ticket, UUID(ref))).transaction_id == UUID(payment)
    history = answer(await turn("show all tickets raised"))
    assert ref in history and "Metro Foods" in history and "Open" in history
    await turn("list all trans")
    assert ref in answer(await turn("show all tickets raised"))
    assert "11–20 of 343" in answer(await turn("show next trans"))
    assert "1–10 of 343" in answer(await turn("prev txns"))
    assert len(model.turns) == 5
    fresh = new_chat(uid, planner_model(STATUS, STATUS, STATUS, STATUS, STATUS))
    assert ref in answer(await fresh(f"status of ticket ID {ref} please"))
    assert ref in answer(await fresh("its status?"))
    assert ref not in answer(await fresh("status of ticket ID XYZ"))
    assert ref not in answer(await fresh("status of ticket 123"))
    assert ref not in answer(await fresh(f"status of ticket {ref[:8]}…{ref[-4:]}"))


async def test_ticket_history_scope_status_and_independent_pages(conversation, planner_model):
    model = planner_model("list_tickets", "list_transactions",
                          dict(tasks=["list_tickets"], ticket_status="closed"))
    turn, db, uid = await conversation(model)
    other, _, _ = await conversation(planner_model("list_tickets", STATUS))
    now = datetime.now(UTC)
    cases = [Ticket(id=uuid4(), user_id=uid, thread_id=str(uuid4()), reason="private reason",
                    status="open" if i else "closed", created_at=now-timedelta(minutes=i)) for i in range(12)]
    async with db.begin() as session:
        session.add_all(cases)
    first = answer(await turn("tickets?"))
    assert "1–10 of 12" in first and "private reason" not in first
    await turn("transactions")
    assert "11–12 of 12" in answer(await turn("next tickets"))
    assert "1–10 of 12" in answer(await turn("previous tickets"))
    closed = answer(await turn("closed tickets"))
    assert "Closed" in closed and str(cases[0].id) in closed and str(cases[1].id) not in closed
    assert "no" in answer(await other("my tickets")).lower()
    assert "couldn’t find" in answer(await other(f"status of ticket {cases[0].id}"))


async def test_reference_lookup_and_payment_complaint_filters(conversation, planner_model):
    turn, db, uid = await conversation(planner_model("get_transaction", "list_complaints",
        dict(tasks=["list_complaints"], filters={"merchants": ["Indigo Home"]}, period="today"),
        dict(tasks=["list_complaints"], period="yesterday")))
    async with db.begin() as session:
        tx = await session.scalar(select(Transaction).where(Transaction.user_id == uid, Transaction.status == "failed"))
        code = tx.reference_code
        case = Complaint(id=uuid4(), user_id=uid, transaction_id=tx.id, reason="private", status="open")
        session.add(case)
    assert "Metro Foods" in answer(await turn(f"details for {code.lower()}"))
    assert str(case.id) in answer(await turn(f"complaints about {code}"))
    assert str(case.id) not in answer(await turn("complaints raised today for Indigo Home"))
    assert str(case.id) not in answer(await turn("complaints raised yesterday"))
    model = planner_model(dict(tasks=["get_case_status"], reference="complaint"), "get_transaction")
    fresh = new_chat(uid, model)
    assert str(case.id) in answer(await fresh(f"status of complaint {case.id}"))
    assert str(tx.id) in answer(await fresh(f"details for {code}"))
    assert code not in str(model.turns) and str(case.id) not in str(model.turns)


async def test_mismatched_references_never_reuse_previous_payment(conversation, planner_model):
    turn, db, uid = await conversation(planner_model(FAILED, "get_transaction", "get_transaction", "create_ticket"))
    other, _, other_uid = await conversation(planner_model("get_transaction"))
    async with db() as session:
        tx = await session.scalar(select(Transaction).where(Transaction.user_id == uid, Transaction.status=="failed"))
    await turn("my failed debit")
    assert "Metro Foods" not in answer(await turn("details of TX-INVALID"))
    assert "Metro Foods" not in answer(await turn(f"details of {tx.reference_code} and {tx.id}"))
    assert "__interrupt__" not in await turn(f"open a ticket about transaction {str(tx.id)[:8]}…")
    assert "not found" in answer(await other(f"details of {tx.reference_code}")).lower()
    result = await execute_action("create_ticket", {"transaction_id": str(tx.id), "reason": "help"},
                                  user_id=other_uid, thread_id=str(uuid4()))
    assert result.code == "NOT_FOUND"


async def test_scoped_card_search_pages_and_total(conversation, planner_model):
    turn, db, uid = await conversation(planner_model(dict(tasks=["list_transactions"], card_selector="4161"),
        "summarize_transactions", dict(tasks=["list_transactions"], card_selector="9999")), "two_active_cards")
    async with db() as session:
        amounts = (await session.scalars(select(Transaction.amount_minor).join(Card).where(
            Transaction.user_id == uid, Card.last4 == "4161"))).all()
    assert len(amounts) > 10
    for msg in ("payments on card 4161", "show next trans", "total for them?"):
        result = await turn(msg)
        assert result["page"]["stats"]["total"] == sum(amounts)
        assert "4161" in answer(result)
    assert "couldn’t find" in answer(await turn("payments on card 9999")).lower()


async def test_ticket_ambiguity_and_unrelated_ticket(conversation, planner_model):
    turn, db, uid = await conversation(planner_model("list_transactions",
        dict(tasks=["create_ticket"], reference="transaction"), "create_ticket"))
    await turn("all payments")
    assert "__interrupt__" not in await turn("raise a ticket about that payment")
    result = await turn("open a support ticket for login problems")
    assert "transaction_id" not in result["__interrupt__"][0].value["args"]
    await turn(True)
    async with db() as session:
        ticket = await session.scalar(select(Ticket).where(Ticket.user_id == uid))
        assert ticket.transaction_id is None


async def test_linked_ticket_checks_payment_again_after_confirmation(conversation, planner_model):
    turn, db, uid = await conversation(planner_model(FAILED, "create_ticket", "create_ticket"))
    payment_id = UUID((await turn("my failed debit"))["selection"][0]["id"])
    assert "__interrupt__" in await turn("create a ticket for it")
    assert "Cancelled" in answer(await turn(False))
    assert "__interrupt__" in await turn("open a ticket for that payment")
    async with db.begin() as session:
        await session.delete(await session.get(Transaction, payment_id))
    assert "Support ticket created" not in answer(await turn(True))
    async with db() as session:
        assert await session.scalar(select(Ticket).where(Ticket.user_id == uid)) is None
