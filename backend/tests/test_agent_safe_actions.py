import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agent import guards
from app.agent.cli import _confirmation_input, _invoke_turn
from app.agent.graph import build_graph, graph_run_config
from app.config import settings
from app.models import AuditLog, Card, Complaint, Ticket, Transaction, User


@pytest.fixture
async def action_database(monkeypatch):
    database_url = os.environ.get("TEST_DATABASE_URL") or settings.database_url
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql("SELECT 1")
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL is unavailable for safe-action checks: {exc}")

    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(guards, "SessionLocal", factory)
    user_id = uuid4()
    other_user_id = uuid4()
    card_id = uuid4()
    active_transaction_id = uuid4()
    reversed_transaction_id = uuid4()
    async with factory() as session:
        async with session.begin():
            session.add_all(
                [
                    User(id=user_id, name="Safe Action Test", email=f"{user_id}@example.test", balance_minor=0),
                    User(id=other_user_id, name="Other Safe Action Test", email=f"{other_user_id}@example.test", balance_minor=0),
                ]
            )
            await session.flush()
            session.add(Card(id=card_id, user_id=user_id, last4="4242", network="Visa", status="active"))
            await session.flush()
            for transaction_id, owner_id, status in (
                (active_transaction_id, user_id, "success"),
                (reversed_transaction_id, user_id, "reversed"),
            ):
                session.add(
                    Transaction(
                        id=transaction_id,
                        user_id=owner_id,
                        card_id=card_id,
                        reference_code=f"T-{transaction_id.hex[:20]}",
                        merchant="Demo Market",
                        amount_minor=12500,
                        currency="INR",
                        status=status,
                        debited=status == "reversed",
                        created_at=datetime.now(UTC),
                    )
                )
    try:
        yield {
            "factory": factory,
            "user_id": user_id,
            "other_user_id": other_user_id,
            "card_id": card_id,
            "active_transaction_id": active_transaction_id,
            "reversed_transaction_id": reversed_transaction_id,
        }
    finally:
        async with factory() as session:
            async with session.begin():
                user_rows = (await session.scalars(select(User).where(User.id.in_([user_id, other_user_id])))).all()
                for user in user_rows:
                    await session.delete(user)
        await engine.dispose()


@pytest.mark.asyncio
async def test_execution_rechecks_guard_and_audits_result(action_database):
    user_id = action_database["user_id"]
    card_id = action_database["card_id"]
    thread_id = str(uuid4())
    args = {"card_id": str(card_id)}

    check = await guards.preflight_action("block_card", args, user_id=user_id, thread_id=thread_id)
    assert check.ok
    assert check.confirmation_text == "Block your Visa card ending 4242?"

    async with action_database["factory"]() as session:
        async with session.begin():
            card = await session.get(Card, card_id)
            card.status = "blocked"

    result = await guards.execute_action("block_card", args, user_id=user_id, thread_id=thread_id)
    assert result.code == "ALREADY_BLOCKED"

    async with action_database["factory"]() as session:
        logs = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert [log.result for log in logs] == ["ALREADY_BLOCKED"]


@pytest.mark.asyncio
async def test_reversed_complaint_and_uuid_ownership_are_rejected(action_database):
    user_id = action_database["user_id"]
    thread_id = str(uuid4())
    reversed_result = await guards.preflight_action(
        "raise_complaint",
        {"transaction_id": str(action_database["reversed_transaction_id"]), "reason": "Payment issue"},
        user_id=user_id,
        thread_id=thread_id,
    )
    assert reversed_result.code == "ALREADY_REVERSED"

    missing_result = await guards.preflight_action(
        "block_card", {"card_id": "not-a-uuid"}, user_id=user_id, thread_id=thread_id
    )
    other_owner_result = await guards.preflight_action(
        "block_card",
        {"card_id": str(action_database["card_id"])},
        user_id=action_database["other_user_id"],
        thread_id=thread_id,
    )
    assert missing_result.code == other_owner_result.code == "NOT_FOUND"

    async with action_database["factory"]() as session:
        logs = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert {log.result for log in logs} == {"ALREADY_REVERSED", "NOT_FOUND"}


@pytest.mark.asyncio
async def test_complaint_applies_once_and_duplicate_is_rejected(action_database):
    user_id = action_database["user_id"]
    thread_id = str(uuid4())
    args = {
        "transaction_id": str(action_database["active_transaction_id"]),
        "reason": "Merchant payment needs review",
    }
    check = await guards.preflight_action("raise_complaint", args, user_id=user_id, thread_id=thread_id)
    assert check.ok
    assert "Demo Market" in check.confirmation_text
    applied = await guards.execute_action("raise_complaint", args, user_id=user_id, thread_id=thread_id)
    assert applied.ok

    duplicate = await guards.preflight_action(
        "raise_complaint", args, user_id=user_id, thread_id=thread_id
    )
    assert duplicate.code == "OPEN_COMPLAINT_EXISTS"
    assert duplicate.record_id == applied.record_id

    async with action_database["factory"]() as session:
        complaints = (
            await session.scalars(
                select(Complaint).where(Complaint.transaction_id == action_database["active_transaction_id"])
            )
        ).all()
        logs = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert len(complaints) == 1
    assert [log.result for log in logs] == [f"APPLIED:{applied.record_id}", "OPEN_COMPLAINT_EXISTS"]


@pytest.mark.asyncio
async def test_tickets_are_unique_per_user_and_thread_and_reuse_existing(action_database):
    user_id = action_database["user_id"]
    other_user_id = action_database["other_user_id"]
    thread_id = str(uuid4())
    args = {"reason": "Please help with my account"}

    first_check = await guards.preflight_action("create_ticket", args, user_id=user_id, thread_id=thread_id)
    assert first_check.ok
    first = await guards.execute_action("create_ticket", args, user_id=user_id, thread_id=thread_id)
    assert first.ok

    second_check = await guards.preflight_action(
        "create_ticket", {"reason": "Different wording"}, user_id=user_id, thread_id=thread_id
    )
    assert second_check.code == "OPEN_TICKET_EXISTS"
    assert second_check.record_id == first.record_id

    other_check = await guards.preflight_action(
        "create_ticket", args, user_id=other_user_id, thread_id=thread_id
    )
    assert other_check.ok
    other = await guards.execute_action("create_ticket", args, user_id=other_user_id, thread_id=thread_id)
    assert other.ok

    async with action_database["factory"]() as session:
        tickets = (await session.scalars(select(Ticket).where(Ticket.thread_id == f"{user_id}:{thread_id}"))).all()
    assert len(tickets) == 1


@pytest.mark.asyncio
async def test_decline_and_reason_limit_are_audited_without_writes(action_database):
    user_id = action_database["user_id"]
    thread_id = str(uuid4())
    long_reason = "x" * (guards.MAX_REASON_LENGTH + 1)
    rejected = await guards.preflight_action(
        "create_ticket", {"reason": long_reason}, user_id=user_id, thread_id=thread_id
    )
    assert rejected.code == "REASON_TOO_LONG"
    declined = await guards.decline_action(
        "create_ticket", {"reason": "Please help"}, user_id=user_id, thread_id=thread_id
    )
    assert declined.code == "DECLINED"

    async with action_database["factory"]() as session:
        tickets = (await session.scalars(select(Ticket).where(Ticket.user_id == user_id))).all()
        logs = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert tickets == []
    assert {log.result for log in logs} == {"REASON_TOO_LONG", "DECLINED"}
    assert all(len(log.args.get("reason", "")) <= guards.MAX_REASON_LENGTH for log in logs)


def test_free_text_confirmation_cannot_approve_a_write():
    assert _confirmation_input("yes") == (True, None)
    assert _confirmation_input("No") == (False, None)
    assert _confirmation_input("please block it") == (False, "please block it")


@pytest.mark.asyncio
async def test_free_text_at_confirmation_cancels_write_and_starts_new_turn(action_database, monkeypatch):
    user_id = action_database["user_id"]
    card_id = action_database["card_id"]
    thread_id = str(uuid4())
    monkeypatch.setattr("builtins.input", lambda _prompt: "please block it")

    class OneWriteModel:
        def __init__(self):
            self.calls = 0

        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "block_card",
                            "args": {"card_id": str(card_id)},
                            "id": "free-text-write",
                        }
                    ],
                )
            return AIMessage(content="I treated that as a new message.")

    graph = build_graph(InMemorySaver(), model=OneWriteModel())
    result = await _invoke_turn(
        graph,
        "Block my card",
        graph_run_config(user_id=str(user_id), thread_id=thread_id),
    )
    assert result["messages"][-1].content == "I treated that as a new message."
    async with action_database["factory"]() as session:
        card = await session.get(Card, card_id)
        logs = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert card.status == "active"
    assert [log.result for log in logs] == ["DECLINED"]


@pytest.mark.asyncio
async def test_graph_confirms_only_first_write_call(action_database):
    user_id = action_database["user_id"]
    card_id = action_database["card_id"]
    thread_id = str(uuid4())

    class TwoWriteModel:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            if any(isinstance(message, ToolMessage) for message in messages):
                return AIMessage(content="The confirmed card action is complete.")
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "block_card",
                        "args": {"card_id": str(card_id)},
                        "id": "first-write",
                    },
                    {
                        "name": "create_ticket",
                        "args": {"reason": "Also make a ticket"},
                        "id": "second-write",
                    },
                ],
            )

    graph = build_graph(InMemorySaver(), model=TwoWriteModel())
    config = graph_run_config(user_id=str(user_id), thread_id=thread_id)
    paused = await graph.ainvoke(
        {"messages": [{"role": "user", "content": "Block my card and open a ticket."}]},
        config=config,
    )
    assert paused["__interrupt__"][0].value["confirmation"] == "Block your Visa card ending 4242?"

    completed = await graph.ainvoke(Command(resume={"approved": True}), config=config)
    assert completed["messages"][-1].content == "The confirmed card action is complete."
    async with action_database["factory"]() as session:
        card = await session.get(Card, card_id)
        tickets = (await session.scalars(select(Ticket).where(Ticket.user_id == user_id))).all()
        logs = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert card.status == "blocked"
    assert tickets == []
    assert {log.result for log in logs} == {"TOO_MANY_WRITES", f"APPLIED:{card_id}"}
