import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent import guards, tools_read
from app.agent.graph import build_graph, graph_run_config
from app.demo_bank import build_account
from app.models import Complaint, User
from app.rag.retrieve import PolicySearchResult

ANCHOR = datetime(2026, 12, 27, 11, 45, 17, tzinfo=UTC)
FOOD, CINEMA = "Food & Dining", "Entertainment & Cinema"


@pytest.fixture
async def bank(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a seeded test database.")
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    for module in (tools_read, guards):
        monkeypatch.setattr(module, "SessionLocal", factory)
    owner = uuid4()
    user, cards, rows, _ = build_account("failed_debited", ANCHOR, visitor_id=owner,
                                         expires_at=ANCHOR + timedelta(days=2))
    try:
        async with factory.begin() as session:
            session.add(user)
            await session.flush()
            session.add_all(cards)
            await session.flush()
            session.add_all(rows)
        yield owner, factory
    finally:
        async with factory.begin() as session:
            if user := await session.get(User, owner):
                await session.delete(user)
        await engine.dispose()


def chat(bank, model):
    graph = build_graph(InMemorySaver(), model=model)
    config = graph_run_config(user_id=str(bank[0]), thread_id=str(uuid4()))

    async def turn(text):
        if isinstance(text, bool):
            snapshot = await graph.aget_state(config)
            pending = snapshot.interrupts[0].value
            value = Command(resume={"confirmation_id": pending["confirmation_id"], "approved": text})
        else:
            value = {"messages": [HumanMessage(content=text)]}
        return await graph.ainvoke(value, config=config)

    return turn


def reply(state):
    return state["messages"][-1].content


def tool_result(state):
    return json.loads(next(m.content for m in reversed(state["messages"]) if isinstance(m, ToolMessage)))


async def test_paginate_across_topics_and_compare_both_even_if_model_omits_one(bank, planner_model):
    model = planner_model("list_transactions", "get_account_balance",
                          dict(tasks=["compare_periods"], filters=dict(categories=[FOOD]),
                               period="2026-12-01..2026-12-27", baseline="2026-11-01..2026-11-30"),
                          "get_financial_summary", "refuse")
    turn = chat(bank, model)
    first = await turn("Show me all my transactions.")
    assert "1–10 of 343" in reply(first)
    assert tool_result(first)["stats"]["count"] == 343
    assert "₹475,598.00" in reply(await turn("My current balance?"))
    comparison = reply(await turn("Compare food and entertainment separately for this month versus last month."))
    assert "Food & Dining | ₹6,542.00 | ₹3,403.00 | −₹3,139.00 | -47.98%" in comparison
    assert "Entertainment & Cinema | ₹0.00 | ₹944.00 | ₹944.00 | N/A" in comparison
    assert "11–20 of 343" in reply(await turn("Show me the next 10 transactions."))
    assert "21–30 of 343" in reply(await turn("y"))
    assert "₹400,598.00" in reply(await turn("Cash flow?"))
    assert "31–40 of 343" in reply(await turn("next 10"))
    assert "own Meridian" in reply(await turn("Show all other customers."))
    assert len(model.turns) == 5
    for messages in model.turns:
        prompt = str(messages)
        assert "Metro Foods" not in prompt and str(bank[0]) not in prompt
        assert len(prompt) < 5000


async def test_analysis_followups_income_and_merchant_unicode(bank, planner_model):
    model = planner_model(
        dict(tasks=["analyze_spending"], group_by="merchant", top=1),
        dict(tasks=["analyze_spending"], reference="merchant", period="2026-11-01..2026-11-30"),
        dict(tasks=["analyze_spending"], filters=dict(merchants=["Maple\u202fResidences"])),
        dict(tasks=["analyze_spending"], filters=dict(categories=["Rent"]), income_share=True),
        dict(tasks=["analyze_spending"], group_by="merchant", top=1, filters=dict(exclude_categories=["Rent"])),
        dict(tasks=["analyze_spending"], filters=dict(categories=[FOOD])),
        dict(tasks=["analyze_spending"], reference="categories"),
        dict(tasks=["analyze_spending"], filters=dict(methods=["UPI", "card"])),
    )
    turn = chat(bank, model)
    assert "Maple Residences | 12 | ₹225,000.00" in reply(await turn("Which merchant got the most?"))
    assert "₹18,750.00" in reply(await turn("How much did I spend there last month?"))
    assert "₹225,000.00" in reply(await turn("Total at Maple Residences?"))
    assert "25.00%" in reply(await turn("What percentage of my income goes towards rent?"))
    assert "Blue Sky Rail | 11 | ₹29,226.00" in reply(await turn("Top merchant excluding rent?"))
    combined = reply(await turn("Food and entertainment combined?"))
    assert all(v in combined for v in ("₹56,325.00", "₹51,692.00", "₹4,633.00"))
    assert "₹47,059.00" in reply(await turn("Which one was higher and by how much?"))
    methods = reply(await turn("How much have I spent using UPI versus cards?"))
    assert "UPI | 188 | ₹173,196.00" in methods and "Card | 112 | ₹82,578.00" in methods
    assert "Bank transfer" not in methods


async def test_filtered_pagination_final_page_and_stable_order(bank, planner_model):
    model = planner_model(dict(tasks=["list_transactions"], order="highest",
                               filters=dict(methods=["UPI"], min_minor=100001)))
    turn = chat(bank, model)
    state = await turn("Show UPI payments above 1000, largest first.")
    rows = []
    for page in range(6):
        if page:
            state = await turn("next")
        result = tool_result(state)
        assert result["stats"]["count"] == 55
        rows.extend(result["transactions"])
    assert len({r["transaction_id"] for r in rows}) == 55
    assert all(r["amount_minor"] > 100000 and r["payment_method"] == "UPI" for r in rows)
    assert [r["amount_minor"] for r in rows] == sorted([r["amount_minor"] for r in rows], reverse=True)
    assert not state["offered_next"]
    assert "no more" in reply(await turn("next"))
    assert "41–50" in reply(await turn("previous"))
    assert len(model.turns) == 1


async def test_failed_payment_policy_and_real_confirmation(bank, planner_model, monkeypatch):
    async def retrieve(query):
        assert "debited" in query
        return [PolicySearchResult("Failed Payments", "Debited", uuid4(),
                                   "Reversal within 5 business days.", 0.91)]

    monkeypatch.setattr(tools_read, "retrieve_policies", retrieve)
    model = planner_model("list_transactions", dict(tasks=["raise_complaint"], reference="transaction"),
                          dict(tasks=["raise_complaint"], reference="transaction"))
    turn = chat(bank, model)
    result = await turn("Find any failed transaction where money was deducted. When will it come back? Provide sources.")
    assert "Metro Foods" in reply(result) and "5 business days" in reply(result)
    assert "Failed Payments · Debited" in reply(result)
    paused = await turn("Raise a complaint for that transaction.")
    assert "Metro Foods" in paused["__interrupt__"][0].value["confirmation"]
    async with bank[1]() as session:
        assert await session.scalar(select(Complaint).where(Complaint.user_id == bank[0])) is None
    done = await turn(True)
    assert "Complaint raised." in reply(done) and len(model.turns) == 2
    duplicate = await turn("Raise the same complaint again.")
    assert "already exists" in reply(duplicate)
    async with bank[1]() as session:
        claims = (await session.scalars(select(Complaint).where(Complaint.user_id == bank[0]))).all()
        assert len(claims) == 1 and str(claims[0].id) in reply(duplicate)


async def test_ambiguous_and_invalid_plans_never_write(bank, planner_model):
    turn = chat(bank, planner_model(
        dict(tasks=["raise_complaint"], filters=dict(categories=["Rent"]), limit=1),
        dict(tasks=["raise_complaint"], transaction_id=str(uuid4())),
        dict(tasks=["get_account_balance"], user_id=str(uuid4())),
        dict(tasks=["analyze_spending"], sql="SELECT 1"),
        None, None,
    ))
    assert "choose one" in reply(await turn("Dispute the rent"))
    assert "provide the transaction ID" in reply(await turn("Dispute a payment"))
    for _ in range(2):
        assert "Could you specify" in reply(await turn("My balance?"))
    assert "retry" in reply(await turn("My balance?"))
    assert "never share" in reply(await turn("OTP [REDACTED]"))


async def test_corrects_incomplete_filters_and_exclusions(bank, planner_model):
    turn = chat(bank, planner_model(
        dict(tasks=["analyze_spending"], filters=dict(categories=["Rent"]), income_share=True),
        dict(tasks=["analyze_spending"], reference="report", group_by="merchant", top=1),
        dict(tasks=["analyze_spending"], filters=dict(methods=["UPI"])),
        dict(tasks=["list_transactions"], filters=dict(status="failed")),
    ))
    assert "25.00%" in reply(await turn("Percentage of income spent on rent?"))
    assert "Blue Sky Rail | 11" in reply(await turn("Exclude rent and tell me which merchant I spent the most on."))
    methods = reply(await turn("How much have I spent using UPI versus cards?"))
    assert "UPI | 188" in methods and "Card | 112" in methods
    assert "Metro Foods" in reply(await turn("Are there any failed transactions?"))


async def test_ambiguous_cards_pending_and_no_policy(bank, planner_model, monkeypatch):
    from app.demo_bank import stable_id

    async def empty(query):
        return []

    monkeypatch.setattr(tools_read, "retrieve_policies", empty)
    turn = chat((stable_id("user:two_active_cards"),), planner_model(
        "block_card", dict(tasks=["block_card"], card_selector="4161")))
    result = await turn("Block my card.")
    assert "Which card" in reply(result) and not result.get("__interrupt__")
    selected = await turn("Block 4161.")
    assert "4161" in selected["__interrupt__"][0].value["confirmation"]
    assert "Cancelled" in reply(await turn(False))
    turn = chat((stable_id("user:pending"),), planner_model(
        dict(tasks=["raise_complaint"], filters=dict(status="pending")), "search_policies"))
    pending = await turn("Raise a complaint for my pending payment.")
    assert "still pending" in reply(pending) and not pending.get("__interrupt__")
    assert "support ticket" in reply(await turn("What is the policy for a missing document?"))


async def test_explicit_row_selection_and_older_page_references(bank, planner_model):
    turn = chat(bank, planner_model(
        "list_transactions",
        dict(tasks=["raise_complaint"], reference="transaction", transaction_number=1),
        dict(tasks=["get_transaction"], transaction_number=1),
        dict(tasks=["get_transaction"], transaction_number=11),
    ))
    first = await turn("Show all my transactions")
    assert "| # | Date (UTC) |" in reply(first)
    ambiguous = await turn("Dispute that payment")
    assert "row number" in reply(ambiguous) and not ambiguous.get("__interrupt__")
    page = await turn("next")
    assert "displayed" in reply(await turn("Show me the transaction in row 1"))
    details = await turn("Details of row 11")
    assert tool_result(page)["transactions"][0]["transaction_id"] in reply(details)


async def test_mixed_requests_fail_safely_when_retrieval_fails(bank, planner_model, monkeypatch):
    async def unavailable(query):
        raise RuntimeError("Private database error")

    monkeypatch.setattr(tools_read, "retrieve_policies", unavailable)
    turn = chat(bank, planner_model(
        dict(tasks=["raise_complaint", "search_policies"], filters=dict(status="failed", debited=True))))
    outcome = await turn("Find a failed debit, cite the policy and open a complaint.")
    assert "Metro Foods" in reply(outcome) and "No action was taken" in reply(outcome)
    assert not outcome.get("__interrupt__") and "Private database error" not in reply(outcome)


async def test_exact_filters_history_and_credit_types(bank):
    from app.agent.financials import Filters

    rows = await tools_read.history(bank[0], Filters(methods=["card"], status="failed", direction="debit",
                                   debited=True, min_minor=129900, max_minor=129900, transaction_type="purchase"))
    assert len(rows) == 1 and rows[0].merchant == "Metro Foods"
    day = rows[0].created_at.date()
    matches = await tools_read.history(bank[0], Filters(merchants=["metro foods"]), (day, day))
    assert [r.id for r in matches] == [rows[0].id]
    credits = await tools_read.history(bank[0], Filters(direction="credit", transaction_type="refund"),
                                       order="oldest")
    assert len(credits) == 2 and credits[0].created_at < credits[1].created_at
    assert sum(r.amount_minor for r in credits) == 67100


@pytest.mark.parametrize("prior", [None, {"filters": None}, {"filters": {"categories": ["Rent", "Travel"]}}])
def test_explicit_categories_win_over_mistaken_reference(prior):
    from app.agent.planner import Plan, prepare

    plan = Plan(tasks=["compare_periods"], reference="categories",
                filters={"categories": ["Rent"]}, period="this_month", baseline="last_month")
    question = ("Compare my spending on food and entertainment separately for this month versus "
                "last month. Include percentage changes for both categories.")
    args = prepare(plan, question, {"report": prior}, ANCHOR.date())["reads"][0]["args"]
    assert args["filters"]["categories"] == [FOOD, CINEMA]
    assert args["group_by"] == "category"


async def test_same_chat_ignores_extra_policy_and_preserves_references(bank, planner_model, monkeypatch):
    lookups = []

    async def retrieve(query):
        lookups.append(query)
        return [PolicySearchResult("Failed Payments", "Debited", uuid4(),
                                   "This is a fictional demo policy for Meridian. Sample only.\n\n"
                                   "The amount is reversed within 5 business days. It goes back to the same balance.\n\n"
                                   "Payment history is available in the app.", 0.95)]

    monkeypatch.setattr(tools_read, "retrieve_policies", retrieve)
    compare = dict(tasks=["compare_periods"], reference="categories", period="2026-12-01..2026-12-27",
                   baseline="2026-11-01..2026-11-30")
    complaint = dict(tasks=["raise_complaint", "search_policies"], reference="transaction")
    turn = chat(bank, planner_model(
        dict(tasks=["list_transactions", "search_policies"], policy_query="Made-up query"),
        compare, "list_transactions", complaint, "list_complaints", complaint, compare))
    first = reply(await turn("Show me all my transactions."))
    assert "1–10 of 343" in first and not lookups and "policy" not in first
    result = reply(await turn("Compare my spending on food and entertainment separately for this month "
                              "versus last month. Include percentage changes for both categories."))
    assert FOOD in result and CINEMA in result and "-47.98%" in result and "N/A" in result
    assert "11–20" in reply(await turn("next"))
    answer = reply(await turn("Find any failed transaction where money was deducted from my account. "
                              "Explain when I will receive my money back according to your company policies "
                              "and provide the sources."))
    assert "Metro Foods" in answer and "5 business days" in answer and "Failed Payments · Debited" in answer
    assert "fictional demo" not in answer and "Payment history" not in answer
    question = "Raise a complaint for that failed transaction."
    assert (await turn(question))["__interrupt__"]
    created = reply(await turn(True))
    reference = created.split("Reference ")[1]
    history = reply(await turn("show me all raised complaints"))
    assert all(term in history for term in (reference, "Metro Foods", "₹1,299.00", "Open"))
    repeated = reply(await turn(question))
    assert reference in repeated and "already exists" in repeated and "business days" not in repeated
    assert len(lookups) == 1
    followup = reply(await turn("Compare both categories with last month."))
    assert FOOD in followup and CINEMA in followup


async def test_complaint_history_is_scoped_paginated_and_read_only(bank, planner_model):
    from app.demo_bank import stable_id
    from app.models import Transaction

    turn = chat(bank, planner_model(
        "list_complaints", "list_transactions",
        dict(tasks=["list_complaints", "raise_complaint", "search_policies"]),
        dict(tasks=["list_complaints"], complaint_status="resolved"),
        dict(tasks=["list_complaints"], complaint_status="open")))
    assert "no complaints" in reply(await turn("Which complaints have I raised?"))
    first = await turn("Show all transactions")
    assert "1–10" in reply(first)
    async with bank[1].begin() as session:
        ids = (await session.scalars(select(Transaction.id).where(Transaction.user_id == bank[0]).limit(12))).all()
        claims = [Complaint(id=uuid4(), user_id=bank[0], transaction_id=tid, reason="private note",
                            status="resolved" if i == 0 else "open", created_at=ANCHOR - timedelta(days=i))
                  for i, tid in enumerate(ids)]
        session.add_all(claims)
    page = await turn("Show me all raised complaints.")
    assert not page.get("__interrupt__")
    assert "1–10 of 12" in reply(page) and "private note" not in reply(page)
    assert str(claims[0].id) in reply(page) and str(claims[-1].id) not in reply(page)
    end = await turn("next")
    assert "11–12 of 12" in reply(end) and str(claims[-1].id) in reply(end)
    assert "no more matching complaints" in reply(await turn("next"))
    assert "11–20 of 343" in reply(await turn("Show me the next 10 transactions"))
    resolved = reply(await turn("Show resolved complaints"))
    assert str(claims[0].id) in resolved and "1–1 of 1" in resolved
    opened = reply(await turn("Which of my complaints are open?"))
    assert "of 11" in opened and str(claims[0].id) not in opened
    other = chat((stable_id("user:open_complaint"),), planner_model("list_complaints"))
    other_reply = reply(await other("Show me all my complaints"))
    assert "Indigo Home" in other_reply and "1–1 of 1" in other_reply
    assert not any(str(c.id) in other_reply for c in claims)


async def test_complaint_page_is_invalidated_only_on_success(bank, planner_model):
    complaint = dict(tasks=["raise_complaint"], reference="transaction", transaction_number=1)
    history = dict(tasks=["list_complaints"], reference="page", page=2)
    turn = chat(bank, planner_model("list_transactions", "list_complaints", complaint, complaint, history))
    transactions = await turn("Show me all my transactions.")
    empty = await turn("Show me all raised complaints.")
    assert empty["complaint_page"]["count"] == 0

    for approved in (False, True):
        pending = await turn("Raise a complaint for transaction 1.")
        assert pending["__interrupt__"]
        assert pending["complaint_page"] == empty["complaint_page"]
        result = await turn(approved)
        if not approved:
            assert result["complaint_page"] == empty["complaint_page"]
            assert "Cancelled" in reply(result)

    assert result["complaint_page"] is None and not result["offered_next"]
    assert result["page"] == transactions["page"]
    reference = reply(result).split("Reference ")[1]
    refreshed = await turn("Show me all raised complaints.")
    assert refreshed["complaint_page"]["args"]["page"] == 1
    assert refreshed["complaint_page"]["count"] == 1
    assert reference in reply(refreshed)
    assert "11–20 of 343" in reply(await turn("Show me the next 10 transactions."))


async def test_repeated_history_reads_start_fresh_and_navigation_reuses_filters(bank, planner_model):
    mistaken = dict(tasks=["list_transactions"], reference="page", page=3)
    turn = chat(bank, planner_model(
        dict(tasks=["list_transactions"], filters=dict(methods=["UPI"])),
        mistaken, mistaken, dict(tasks=["list_transactions"], page=2)))
    filtered = await turn("List UPI transactions")
    following = await turn("Could you show me the next page of transactions?")
    assert following["page"]["args"]["page"] == 2
    assert following["page"]["args"]["filters"] == filtered["page"]["args"]["filters"]
    assert "1–10 of 343" in reply(await turn("Show all my transactions"))
    assert "11–20 of 343" in reply(await turn("next"))
    assert "1–10 of 343" in reply(await turn("Show all my transactions"))
    assert "11–20 of 343" in reply(await turn("Show page 2 of my transactions"))
