"""Memory regressions exercise checkpointed graphs with real account reads."""
import json

import pytest

URBAN = dict(tasks=["list_transactions"], filters={"merchants": ["Urban Loom"]})


def reply(state):
    return state["messages"][-1].content


async def test_followup_card_after_case_and_approval(conversation, planner_model):
    model = planner_model("list_complaints", "list_cards", dict(tasks=["block_card"], reference="card",
                                                               card_selector="4111"), "list_cards")
    turn, _, _ = await conversation(model)
    await turn("list all complaints")
    cards = await turn("list all cards")
    assert cards["focus"] == "card"
    pending = await turn("block that")
    assert "4111" in pending["__interrupt__"][0].value["confirmation"]
    assert len(pending["recent_turns"]) == 2
    assert "4111" in model.turns[2][1].content and cards["cards"][0]["card_id"] not in model.turns[2][1].content
    done = await turn(True)
    assert done["cards"][0]["status"] == "blocked"
    assert len(done["recent_turns"]) == 3 and "blocked" in done["recent_turns"][-1]["assistant"]
    assert "Blocked" in reply(await turn("list all cards"))


async def test_card_reference_ambiguous_or_changed(conversation, planner_model, monkeypatch):
    from app.agent import tools_read

    model = planner_model("list_cards", dict(tasks=["block_card"], reference="card", card_selector="4161"))
    turn, _, _ = await conversation(model, "two_active_cards")
    await turn("list all cards")
    choice = await turn("block that")
    assert "Which card" in reply(choice) and "__interrupt__" not in choice
    turn, _, _ = await conversation(planner_model("list_cards", dict(tasks=["block_card"], reference="card")))
    await turn("list all cards")
    original = tools_read.cards_for_user

    async def changed(uid):
        from uuid import uuid4
        cards = await original(uid)
        cards[0].id = uuid4()
        return cards

    monkeypatch.setattr(tools_read, "cards_for_user", changed)
    result = await turn("block it")
    assert "__interrupt__" not in result and "changed" in reply(result)


async def test_merchant_and_total_replay(conversation, planner_model):
    model = planner_model(dict(tasks=["list_transactions"], filters={"merchants": ["lime cafe"]}),
                          URBAN, dict(tasks=["get_transaction"], detail="amount", reference="transaction"))
    turn, _, _ = await conversation(model)
    assert "Lime Café" in reply(await turn("list all trans of lime cafe"))
    before = await turn("list all trans of urban loom")
    expected = sum(row["amount_minor"] for row in before["selection"])
    assert before["page"]["stats"]["total"] == expected == 1882400
    result = await turn("what is toital amount")
    assert "₹18,824.00" in reply(result) and "8 matching" in reply(result)
    assert before["page"] == result["page"]


async def test_scope_and_page_survive_aggregation(conversation, planner_model):
    model = planner_model(dict(tasks=["list_transactions"], filters={"methods": ["UPI"], "min_minor": 100001}),
                          "summarize_transactions", dict(tasks=["list_transactions"], filters={"merchants": ["Absent"]}),
                          "summarize_transactions")
    turn, _, _ = await conversation(model)
    await turn("UPI over 1000")
    second = await turn("next")
    result = await turn("average and total for all those?")
    assert "55 matching" in reply(result) and "Average" in reply(result)
    assert second["page"] == result["page"]
    assert "21–30" in reply(await turn("next"))
    await turn("show payments at Absent")
    assert "no matches" in reply(await turn("what's the total?")).lower()


async def test_turns_and_summary_are_compact_and_private(conversation, planner_model):
    model = planner_model(URBAN, "list_cards", "get_account_balance", "list_complaints", "get_account_balance")
    turn, _, uid = await conversation(model)
    history = await turn("list all trans of Urban Loom")
    await turn("my cards")
    await turn("balance")
    await turn("all complaints")
    await turn("check the balance again")
    text = model.turns[-1][1].content
    context = json.loads(text)
    assert "Urban Loom" in str(context["summary"])
    assert len(context["recent_turns"]) == 3
    assert context["recent_turns"][0]["user"] == "my cards"
    assert "4111" in context["recent_turns"][0]["assistant"]
    assert "transaction_id" not in text and str(uid) not in text
    assert history["selection"][0]["id"] not in text and "Date (UTC)" not in text


def test_dynamic_budget_keeps_pairs_and_reserves_for_schema_and_output(monkeypatch):
    from datetime import date

    from app.agent.context import planner_messages, request_tokens
    from app.agent.planner import planner_schema
    from app.agent.provider import ModelUnavailable, OUTPUT_TOKENS
    from app.config import settings

    turns = [dict(user=f"question {i} " + "x" * 150, assistant=f"answer {i}") for i in range(3)]
    state = dict(recent_turns=turns, focus="transaction", selection_count=1, summary=["older outcome"])
    schema = planner_schema()
    params = ("plan", "recent?", date.today(), schema)
    all_messages = planner_messages(state, *params)
    estimate = request_tokens(all_messages, schema)
    assert estimate > request_tokens(all_messages, {}) > OUTPUT_TOKENS
    monkeypatch.setattr(settings, "planner_token_budget", estimate - 1)
    smaller = planner_messages(state, *params)
    assert request_tokens(smaller, schema) <= settings.planner_token_budget
    assert json.loads(smaller[1].content)["recent_turns"] == turns[1:]
    assert smaller[-1].content == "recent?" and len(state["recent_turns"]) == 3
    with pytest.raises(ModelUnavailable, match="too long"):
        planner_messages(state, "plan", "💵" * 1000, date.today(), schema)


async def test_long_thread_summary_bounded_and_isolated(conversation, planner_model):
    model = planner_model(*(["get_account_balance", "list_cards"] * 6))
    turn, _, _ = await conversation(model)
    for _ in range(6):
        await turn("balance")
        state = await turn("show me my cards")
    assert len(state["recent_turns"]) == 3 and len(state["summary"]) == 2
    assert len(model.turns) == 12  # summarization has no provider calls
    other_model = planner_model("help")
    other, _, _ = await conversation(other_model)
    await other("hello")
    context = json.loads(other_model.turns[0][1].content)
    assert context["summary"] == [] and context["recent_turns"] == [] and "cards" not in context


async def test_failed_card_read_discards_old_target(conversation, planner_model, monkeypatch):
    from app.agent import tools_read

    model = planner_model("list_cards", "list_cards", dict(tasks=["block_card"], reference="card"))
    turn, _, _ = await conversation(model)
    await turn("show cards")
    original = tools_read.cards_for_user

    async def broken(_):
        raise RuntimeError("temporary lookup failure")

    monkeypatch.setattr(tools_read, "cards_for_user", broken)
    failed = await turn("show cards again")
    assert failed["cards"] == []
    monkeypatch.setattr(tools_read, "cards_for_user", original)
    assert "__interrupt__" not in await turn("block that")


async def test_recompute_statistics_with_new_database_values(conversation, planner_model):
    from sqlalchemy import update
    from app.models import Transaction

    turn, db, uid = await conversation(planner_model(URBAN, "summarize_transactions"))
    first = await turn("Urban Loom purchases")
    async with db.begin() as session:
        await session.execute(update(Transaction).where(
            Transaction.user_id == uid, Transaction.merchant == "Urban Loom"
        ).values(amount_minor=Transaction.amount_minor + 100))
    fresh = await turn("total amount?")
    assert fresh["page"]["stats"]["total"] == first["page"]["stats"]["total"] + 800
    assert "₹18,832.00" in reply(fresh)


async def test_new_date_cannot_silently_reuse_all_history(conversation, planner_model):
    model = planner_model(URBAN, dict(tasks=["summarize_transactions"], period="last_month"))
    turn, _, _ = await conversation(model)
    await turn("Urban Loom transactions")
    monthly = await turn("total for last month?")
    assert "18,824" not in reply(monthly)


async def test_retry_budget_and_secret_masking(conversation, planner_model):
    from app.agent.context import request_tokens
    from app.config import settings

    model = planner_model(None, "get_account_balance")
    turn, _, _ = await conversation(model)
    await turn("My OTP is 123456")
    await turn("balance please")
    assert len(model.turns) == 2 and "123456" not in str(model.turns)
    assert all(request_tokens(messages, model.schema) <= settings.planner_token_budget for messages in model.turns)


def test_old_checkpoint_restores_complete_turns_without_tool_payloads():
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from app.agent.context import previous_turns

    state = dict(messages=[
        HumanMessage(content="list cards"),
        AIMessage(content="", tool_calls=[{"name": "list_cards", "args": {}, "id": "call"}]),
        ToolMessage(content="private tool result", tool_call_id="call"),
        AIMessage(content="Visa •••• 4111 · Active"),
        HumanMessage(content="block that"),
    ])
    assert previous_turns(state) == [{"user": "list cards", "assistant": "Visa •••• 4111 · Active"}]


async def test_card_clarification_can_recover_only_for_explicit_request(conversation, planner_model):
    model = planner_model("list_cards", "clarify", dict(tasks=["block_card"], reference="card"))
    turn, _, _ = await conversation(model)
    await turn("my cards")
    result = await turn("block that")
    assert "4111" in result["__interrupt__"][0].value["confirmation"]
    await turn(False)


async def test_incomplete_list_cannot_use_single_visible_row_as_total(conversation, planner_model):
    turn, _, _ = await conversation(planner_model(
        dict(tasks=["list_transactions"], filters={"merchants": ["Urban Loom"]}, limit=1),
        "summarize_transactions"))
    result = await turn("Show one of my Urban Loom payments")
    assert len(result["selection"]) == 1 and result["selection_count"] == 8
    summary = await turn("Total for all of them?")
    assert "18,824.00" in reply(summary) and "8 matching" in reply(summary)
    assert "2–2 of 8" in reply(await turn("next"))
