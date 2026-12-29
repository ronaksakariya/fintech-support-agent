"""Conversation contracts exercise real tools, visitor records and write guards."""

import pytest
from sqlalchemy import select

from app.models import Complaint

FAILED = dict(tasks=["list_transactions"], filters={"status": "failed", "debited": True})
COMPLAIN = dict(tasks=["raise_complaint"], reference="transaction")
STATUS = dict(tasks=["get_case_status"], reference="complaint")


def answer(state):
    return state["messages"][-1].content


async def test_live_transcript_with_detours_and_one_repair(conversation, planner_model):
    model = planner_model(FAILED, dict(tasks=["get_transaction"], reference="merchant"),
                          "get_account_balance", COMPLAIN, "list_complaints", STATUS,
                          "clarify", COMPLAIN)
    turn, db, uid = await conversation(model)
    first = await turn("Find my failed debited transaction")
    assert "Metro Foods" in answer(first)
    followup = await turn("who was the merchant")
    assert "Metro Foods" in answer(followup) and "Which merchant" not in answer(followup)
    context = model.turns[1][1].content
    assert "Metro Foods" in context and str(uid) not in context
    assert first["selection"][0]["id"] not in context
    await turn("balance pls")
    prompt = await turn("raise a complaint for this failed trans")
    assert "Metro Foods" in prompt["__interrupt__"][0].value["confirmation"]
    created = await turn(True)
    ref = answer(created).split("Reference ")[1]
    assert ref in answer(await turn("Show me all raised complaints"))
    status = answer(await turn("what is its status?"))
    assert "open" in status.lower() and ref in status
    repeated = await turn("Raise a complaint for that failed transaction again.")
    assert ref in answer(repeated) and "already exists" in answer(repeated)
    assert "__interrupt__" not in repeated and len(model.turns) == 8
    async with db() as session:
        rows = (await session.scalars(select(Complaint).where(Complaint.user_id == uid))).all()
        assert len(rows) == 1
        rows[0].status = "resolved"
        await session.commit()
    assert all(ref not in str(messages) for messages in model.turns)


async def test_merchant_report_switch_and_new_empty_lookup(conversation, planner_model):
    model = planner_model(dict(tasks=["analyze_spending"], group_by="merchant", top=1),
                          FAILED, dict(tasks=["analyze_spending"], reference="merchant"),
                          dict(tasks=["list_transactions"], filters={"merchants": ["Absent"]}),
                          dict(tasks=["get_transaction"], reference="transaction"))
    turn, _, _ = await conversation(model)
    assert "Maple Residences" in answer(await turn("my biggest merchant?"))
    await turn("find my failed payment")
    spending = answer(await turn("how much did i spend there?"))
    assert "Metro Foods" in spending and "₹0.00" in spending and "Maple" not in spending
    await turn("Find payments at Absent")
    assert "which transaction" in answer(await turn("what did that payment cost?")).lower()


async def test_ticket_status_and_reuse(conversation, planner_model):
    model = planner_model("create_ticket", dict(tasks=["get_case_status"], reference="ticket"), "create_ticket")
    turn, _, _ = await conversation(model, "empty_history")
    assert (await turn("open a ticket"))["__interrupt__"]
    ref = answer(await turn(True)).split("Reference ")[1]
    info = answer(await turn("ticket status?"))
    assert ref in info and "open" in info.lower()
    assert ref in answer(await turn("open it again"))


@pytest.mark.parametrize(("profile", "filters", "question", "expected"), [
    ("pending", {"status": "pending"}, "complaint for pending payment", "still pending"),
    ("already_reversed", {"status": "reversed"}, "complain about reversal", "already reversed"),
    ("open_complaint", {"merchants": ["Indigo Home"]}, "dispute Indigo Home", "already exists"),
    ("duplicate_charge", {"merchants": ["Northwind Market"]}, "dispute Northwind", "choose one"),
    ("same_amount", {"min_minor": 50000, "max_minor": 50000}, "dispute ₹500", "choose one"),
])
async def test_profile_guards(conversation, planner_model, profile, filters, question, expected):
    turn, _, _ = await conversation(planner_model(dict(tasks=["raise_complaint"], filters=filters)), profile)
    state = await turn(question)
    assert expected in answer(state) and "__interrupt__" not in state


async def test_ambiguous_selection_stays_ambiguous_even_when_only_one_row_displayed(conversation, planner_model):
    model = planner_model(dict(tasks=["list_transactions"], limit=1, filters={"merchants": ["Corner Store"]}),
                          COMPLAIN)
    turn, _, _ = await conversation(model, "same_amount")
    await turn("show a Corner Store payment")
    result = await turn("Dispute that one")
    assert "__interrupt__" not in result and "row" in answer(result).lower()


async def test_blocked_and_multi_card_profiles(conversation, planner_model):
    turn, _, _ = await conversation(planner_model(dict(tasks=["block_card"], card_selector="4151")), "blocked_card")
    assert "already blocked" in answer(await turn("block 4151"))
    turn, _, _ = await conversation(planner_model("block_card", dict(tasks=["block_card"], card_selector="4161")),
                                     "two_active_cards")
    assert "Which card" in answer(await turn("block card"))
    assert (await turn("4161"))["__interrupt__"]
    assert "Cancelled" in answer(await turn(False))


async def test_largest_purchase_preserves_payment_focus(conversation, planner_model):
    model = planner_model(dict(tasks=["list_transactions"], order="highest", limit=1,
                               filters=dict(status="success", transaction_type="purchase")),
                          dict(tasks=["get_transaction"], reference="transaction", detail="merchant"))
    turn, _, _ = await conversation(model, "general")
    assert "82,000" in answer(await turn("Largest purchase?"))
    reply = answer(await turn("merchnt?"))
    assert "Summit Electronics" in reply and "Transaction ID" not in reply


async def test_malformed_plan_repaired_once_before_execution(conversation, planner_model):
    model = planner_model(None, "get_account_balance", None, None)
    turn, _, _ = await conversation(model)
    assert "475,598" in answer(await turn("balance?"))
    assert "retry" in answer(await turn("balance again?")).lower()
    assert len(model.turns) == 4


async def test_merchant_ambiguity_and_changed_report_period(conversation, planner_model):
    model = planner_model(dict(tasks=["list_transactions"], filters={"merchants": ["Corner Store"]}),
                          dict(tasks=["get_transaction"], reference="merchant", detail="merchant"),
                          dict(tasks=["analyze_spending"], group_by="merchant", top=1, period="this_month",
                               filters=dict(categories=["Food & Dining"])),
                          dict(tasks=["analyze_spending"], reference="report", period="last_month"))
    turn, _, _ = await conversation(model, "same_amount")
    await turn("show my payments at Corner Store")
    assert "Corner Store" in answer(await turn("merchant for those?"))
    await turn("top food merchant this month")
    final = await turn("what about last month?")
    assert final["report"]["top"] == 1 and final["report"]["group_by"] == "merchant"
    assert final["report"]["filters"]["categories"] == ["Food & Dining"]


async def test_invalid_lookup_blocks_confirmation_and_clears_stale_reference(conversation, planner_model, monkeypatch):
    from app.agent import tools_read

    turn, _, _ = await conversation(planner_model(FAILED, COMPLAIN, COMPLAIN))
    await turn("show my failed debited payment")
    original = tools_read._transaction_data

    def wrong_transaction(row):
        return {**original(row), "transaction_id": "different-record"}

    monkeypatch.setattr(tools_read, "_transaction_data", wrong_transaction)
    result = await turn("raise a complaint on it")
    assert "No action was taken" in answer(result) and not result.get("__interrupt__")
    assert result["selection"] == []
    retry = await turn("try again")
    assert "__interrupt__" not in retry and "couldn’t verify an action" in answer(retry).lower()


async def test_incomplete_comparison_cannot_be_presented_as_complete(conversation, planner_model, monkeypatch):
    from app.agent import tools_read

    model = planner_model(dict(tasks=["compare_periods"], period="this_month", baseline="last_month"))
    turn, _, _ = await conversation(model)
    monkeypatch.setattr(tools_read, "compare", lambda *args: [
        dict(name="Food & Dining", earlier=100, later=200, change=100, percent="100.00")])
    result = await turn("compare food and entertainment with last month")
    assert "retry" in answer(result) and not result.get("report")


async def test_recheck_case_status_and_payment_link(conversation, planner_model):
    model = planner_model("list_complaints", STATUS, dict(tasks=["get_transaction"], reference="complaint",
                                                           detail="merchant"))
    turn, db, uid = await conversation(model, "open_complaint")
    shown = await turn("Show me all raised complaints")
    ref = shown["complaints"][0]["reference"]
    async with db.begin() as session:
        case = await session.scalar(select(Complaint).where(Complaint.user_id == uid))
        case.status = "resolved"
    status = answer(await turn("Any update on it?"))
    assert "Resolved" in status and ref in status
    assert "Indigo Home" in answer(await turn("Who was the merchant on that payment?"))


async def test_correction_cannot_add_unrequested_action(conversation, planner_model):
    model = planner_model(None, "create_ticket")
    turn, _, _ = await conversation(model)
    response = await turn("My balance?")
    assert not response.get("__interrupt__") and "retry" in answer(response)


def test_sensitive_input_and_trace_data():
    from app.agent.privacy import mask_sensitive_text, mask_trace

    text = mask_sensitive_text("PIN is 1234 CVV: 876 Password=example! OTP 675432")
    assert all(secret not in text for secret in ("1234", "876", "example!", "675432"))
    assert "Metro Foods" not in str(mask_trace(data={"messages": ["Metro Foods"]}))


async def test_status_uses_current_subject_even_if_model_echoes_old_payment(conversation, planner_model):
    stale = dict(tasks=["get_transaction"], reference="transaction", transaction_number=1, detail="status")
    model = planner_model(FAILED, COMPLAIN, "list_complaints", stale, stale)
    turn, _, _ = await conversation(model)
    await turn("failed payments")
    await turn("dispute that")
    ref = answer(await turn(True)).split("Reference ")[1]
    await turn("all my complaints")
    assert ref in answer(await turn("What is its status?"))
    assert "Failed" in answer(await turn("What is the payment status?"))


async def test_concurrent_approvals_use_one_record(conversation, planner_model):
    import asyncio
    from uuid import uuid4

    from app.agent.guards import execute_action

    turn, db, uid = await conversation(planner_model(FAILED, COMPLAIN))
    await turn("my failed debit")
    pending = await turn("dispute this")
    args = pending["__interrupt__"][0].value["args"]
    results = await asyncio.gather(*(execute_action("raise_complaint", args, user_id=uid, thread_id=str(uuid4()))
                                     for _ in range(2)))
    assert {r.code for r in results} == {"APPLIED", "OPEN_COMPLAINT_EXISTS"}
    async with db() as session:
        case = (await session.scalars(select(Complaint).where(Complaint.user_id == uid))).one()
        assert all(r.record_id == case.id for r in results)


async def test_ids_stay_out_of_context_and_cannot_cross_visitors(conversation, planner_model):
    owner_turn, _, _ = await conversation(planner_model(FAILED))
    payment = (await owner_turn("my failed transaction"))["selection"][0]["id"]
    model = planner_model("get_transaction", "get_account_balance")
    other_turn, _, _ = await conversation(model)
    result = await other_turn(f"Details for transaction {payment}")
    assert "not found" in answer(result) and not result["selection"]
    await other_turn("my balance?")
    assert payment not in str(model.turns)


@pytest.mark.parametrize("detour", [False, True])
async def test_new_dispute_requires_payment_even_if_model_uses_case_as_target(conversation, planner_model, detour):
    wrong_target = dict(tasks=["raise_complaint"], reference="complaint")
    model = planner_model(FAILED, *(["list_complaints"] if detour else []), wrong_target)
    turn, _, _ = await conversation(model)
    await turn("look up my failed debit")
    if detour:
        await turn("my complaint history")
    request = await turn("Raise a complaint for this failed transaction.")
    assert "Metro Foods" in request["__interrupt__"][0].value["confirmation"]
    await turn(False)


async def test_incompatible_selected_payment_cannot_be_disputed(conversation, planner_model):
    model = planner_model(FAILED, dict(tasks=["raise_complaint"], reference="transaction",
                                      filters={"status": "pending"}))
    turn, _, _ = await conversation(model)
    await turn("my failed debit")
    result = await turn("raise a complaint for my pending transaction")
    assert "__interrupt__" not in result and "pending" in answer(result).lower()


async def test_no_policy_evidence_prevents_mixed_action(conversation, planner_model, monkeypatch):
    from app.agent import tools_read

    async def missing(query):
        return []

    monkeypatch.setattr(tools_read, "retrieve_policies", missing)
    model = planner_model(FAILED, dict(tasks=["raise_complaint", "search_policies"], reference="transaction"))
    turn, _, _ = await conversation(model)
    await turn("failed debit")
    result = await turn("check the policy and dispute that if eligible")
    assert not result.get("__interrupt__")
    assert "support ticket" in answer(result) and "No action was taken" in answer(result)


@pytest.mark.model_download
async def test_pending_policy_with_real_retrieval(conversation, planner_model, monkeypatch):
    from app.rag import retrieve

    model = planner_model(dict(tasks=["list_transactions", "search_policies"],
                               filters={"status": "pending"}, policy_query="How long can a pending payment take to settle?"),
                          COMPLAIN)
    turn, db, _ = await conversation(model, "pending")
    monkeypatch.setattr(retrieve, "SessionLocal", db)
    result = await turn("Find my pending payment and explain how long to wait with policy sources")
    assert "Pending payments" in answer(result) and "2 business days" in answer(result)
    attempt = await turn("Dispute it")
    assert "still pending" in answer(attempt) and "__interrupt__" not in attempt


async def test_confirming_one_card_keeps_other_card_active(conversation, planner_model):
    from app.models import Card

    model = planner_model(dict(tasks=["block_card"], card_selector="4161"), "list_cards")
    turn, db, uid = await conversation(model, "two_active_cards")
    prompt = await turn("block my card ending 4161")
    assert "4161" in prompt["__interrupt__"][0].value["confirmation"]
    await turn(True)
    async with db() as session:
        cards = (await session.scalars(select(Card).where(Card.user_id == uid))).all()
        assert len(cards) == 2
        assert all(c.status == ("blocked" if c.last4 == "4161" else "active") for c in cards)
    result = answer(await turn("show cards"))
    assert "Blocked" in result and "Active" in result
