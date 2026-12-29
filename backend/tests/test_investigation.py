from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.agent.investigation import investigate
from app.agent.planner import Plan, prepare
from app.agent.replies import render
from app.models import Complaint, Transaction


def payment(minutes, amount=10000, **extra):
    fields = dict(id=uuid4(), merchant="Café", category="Food", amount_minor=amount,
                  currency="INR", status="success", direction="debit", debited=True,
                  transaction_type="purchase", created_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes))
    return Transaction(**(fields | extra))


def test_duplicate_boundary_and_distinct_payments():
    earlier = payment(-10, merchant="Cafe")
    later = payment(0)
    rows = [earlier, later, payment(11), payment(1, status="pending"), payment(2, 10001),
            payment(3, merchant="Another"), payment(4, direction="credit")]
    result = investigate(rows, {later.id}, "duplicates")
    assert result["pairs"] == [(earlier, later)]
    assert not investigate(rows, {rows[2].id}, "duplicates")["pairs"]


def test_unusual_uses_only_strictly_earlier_comparable_purchases():
    prior = [payment(i) for i in range(5)]
    high = payment(10, 30000)
    result = investigate([*prior, high, payment(10, 90000), payment(11, 90000)], {high.id}, "unusual")
    assert result["outliers"] == [(high, 5, 10000, 10000)]
    assert investigate(prior[:4] + [high], {high.id}, "unusual")["insufficient"] == 1
    regular = payment(10, 29999)
    assert not investigate(prior + [regular], {regular.id}, "unusual")["outliers"]


@pytest.mark.parametrize("checked", [0, 12])
def test_zero_unusual_purchases_has_no_finding_explanation(checked):
    data = dict(kind="unusual", checked=checked, unusual_count=0, unusual=[], insufficient=0, transactions=[])
    reply = render("investigate_transactions", data, {"filters": {}, "date_from": None, "date_to": None})
    assert "Unusual purchases: **0**." in reply
    assert "These exceed" not in reply
    assert ("no eligible purchases" in reply) == (checked == 0)


async def test_duplicate_selection_confirmation_and_repeat(conversation, planner_model):
    model = planner_model("investigate_transactions",
        dict(tasks=["raise_complaint"], reference="transaction", transaction_number=2),
        dict(tasks=["raise_complaint"], reference="transaction", transaction_number=2))
    turn, db, visitor = await conversation(model, "duplicate_charge")
    result = await turn("Was I charged twice?")
    assert len(result["selection"]) == 2
    second = result["selection"][1]["id"]
    invalid = await turn("Show row 9")
    assert "choose a row" in invalid["messages"][-1].content
    details = await turn("Show me the second one")
    assert second in details["messages"][-1].content
    assert len(model.turns) == 1
    pending = await turn("Raise a complaint about that payment")
    assert pending["__interrupt__"][0].value["args"]["transaction_id"] == second
    created = await turn(True)
    reference = created["messages"][-1].content.split("Reference ")[1]
    again = await turn("Raise that complaint again")
    assert reference in again["messages"][-1].content and "__interrupt__" not in again
    async with db() as session:
        complaints = (await session.scalars(select(Complaint).where(Complaint.user_id == visitor))).all()
        assert [(str(c.id), str(c.transaction_id)) for c in complaints] == [(reference, second)]


async def test_seeded_unusual_and_isolation(conversation, planner_model):
    lookup = dict(tasks=["investigate_transactions"], investigation_kind="unusual", period="last_30_days")
    turn, _, _ = await conversation(planner_model(lookup), "general")
    state = await turn("Find unusual spending over the last 30 days")
    assert "Summit Electronics" in state["messages"][-1].content
    assert "₹82,000.00" in state["messages"][-1].content
    empty, _, _ = await conversation(planner_model(lookup), "empty_history")
    state = await empty("Find unusual spending over the last 30 days")
    assert "no eligible purchases" in state["messages"][-1].content and state["selection"] == []


@pytest.mark.parametrize("changes", [
    {"status": "pending"}, {"status": "reversed"}, {"status": "failed"},
    {"direction": "credit"}, {"debited": False}, {"transaction_type": "transfer"},
    {"merchant": "Another"}, {"amount_minor": 9999}, {"currency": "USD"},
])
def test_similar_but_ineligible_pair(changes):
    first = payment(0)
    second = payment(1, **changes)
    assert not investigate([first, second], {first.id, second.id}, "both")["pairs"]


async def test_investigation_with_conditional_write_and_old_selection(conversation, planner_model):
    turn, _, _ = await conversation(planner_model("list_transactions",
        dict(tasks=["investigate_transactions", "raise_complaint"], investigation_kind="duplicates"),
        dict(tasks=["raise_complaint"], reference="transaction")), "duplicate_charge")
    await turn("List my transactions")
    result = await turn("Check for duplicates and help me complain if necessary")
    assert "__interrupt__" not in result and len(result["selection"]) == 2
    result = await turn("Raise a complaint about that payment")
    assert "__interrupt__" not in result and "Which transaction" in result["messages"][-1].content


async def test_old_baseline_and_requested_period_with_merchant_filter(conversation, planner_model):
    lookup = dict(tasks=["investigate_transactions"], investigation_kind="unusual",
                  filters={"merchants": ["Summit Electronics"]}, period="last_30_days")
    turn, _, _ = await conversation(planner_model(lookup, lookup | {"period": "yesterday"},
                                                 lookup | {"period": "today"}), "general")
    for question in ("Check unusual spending at Summit Electronics in the last 30 days",
                     "Check Summit Electronics yesterday"):
        result = await turn(question)
        assert len(result["selection"]) == 1 and result["selection"][0]["merchant"] == "Summit Electronics"
        assert "earlier purchases" in result["messages"][-1].content
    result = await turn("Check Summit Electronics today")
    assert result["selection"] == []


def test_refund_question_does_not_date_the_original_failed_payment():
    today = date(2026, 1, 9)
    for suffix, expected in (("", None), (" from yesterday", date(2026, 1, 8))):
        plan = Plan(tasks=["list_transactions", "search_policies"], period="yesterday" if suffix else "today")
        result = prepare(plan, f"Find my failed debited transaction{suffix} and tell me when I will get my money back.",
                         {}, today)
        args = next(call["args"] for call in result["reads"] if call["name"] == "list_transactions")
        assert args["date_from"] == args["date_to"] == expected
        assert args["filters"]["status"] == "failed" and args["filters"]["debited"] is True
