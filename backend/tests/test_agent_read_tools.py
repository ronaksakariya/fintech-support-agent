import os
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.cli import _psycopg_connection_string
from app.agent.graph import build_graph, graph_run_config
from app.agent.tools_read import READ_TOOLS
from app.config import settings
from app.scripts.seed import stable_id


def test_read_tool_schemas_hide_runtime_and_user_identity() -> None:
    assert {tool.name for tool in READ_TOOLS} == {
        "search_policies",
        "list_transactions",
        "get_transaction",
        "list_cards",
    }
    for read_tool in READ_TOOLS:
        schema = read_tool.tool_call_schema.model_fields
        assert "user_id" not in schema
        assert "runtime" not in schema


class RecordingModel:
    def __init__(self) -> None:
        self.turns: list[list[object]] = []
        self.bound_tools: list[str] = []

    def bind_tools(self, tools):
        self.bound_tools = [tool.name for tool in tools]
        return self

    async def ainvoke(self, messages):
        self.turns.append(list(messages))
        return AIMessage(content="I have your earlier message in this conversation.")


class CardCallingModel(RecordingModel):
    async def ainvoke(self, messages):
        self.turns.append(list(messages))
        if any(isinstance(message, ToolMessage) for message in messages):
            return AIMessage(content="I checked the cards on this account.")
        return AIMessage(
            content="",
            tool_calls=[{"name": "list_cards", "args": {}, "id": "list-cards-call"}],
        )


@pytest.mark.asyncio
async def test_postgres_checkpointer_retains_earlier_cli_turns() -> None:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    database_url = os.environ.get("TEST_DATABASE_URL") or settings.database_url
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql("SELECT 1")
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL is unavailable for the checkpoint test: {exc}")

    thread_id = str(uuid4())
    user_id = str(stable_id("user:failed_debited"))
    fake_model = RecordingModel()

    try:
        async with AsyncPostgresSaver.from_conn_string(
            _psycopg_connection_string(database_url)
        ) as checkpointer:
            await checkpointer.setup()
            graph = build_graph(checkpointer, model=fake_model)  # type: ignore[arg-type]
            config = graph_run_config(user_id=user_id, thread_id=thread_id)
            await graph.ainvoke(
                {"messages": [HumanMessage(content="Remember phrase blue mango.")]}, config=config
            )
            await graph.ainvoke(
                {"messages": [HumanMessage(content="What phrase did I ask you to remember?")]},
                config=config,
            )

            card_model = CardCallingModel()
            card_graph = build_graph(checkpointer, model=card_model)  # type: ignore[arg-type]
            card_result = await card_graph.ainvoke(
                {"messages": [HumanMessage(content="List my cards.")]},
                graph_run_config(user_id=user_id, thread_id=str(uuid4())),
            )

        second_turn_text = " ".join(
            str(message.content) for message in fake_model.turns[1]
        )
        assert "Remember phrase blue mango." in second_turn_text
        assert fake_model.bound_tools == [
            "search_policies",
            "list_transactions",
            "get_transaction",
            "list_cards",
            "block_card",
            "raise_complaint",
            "create_ticket",
        ]

        tool_messages = [message for message in card_result["messages"] if isinstance(message, ToolMessage)]
        assert len(tool_messages) == 1
        assert '"last4"' in tool_messages[0].content
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_read_helpers_scope_transactions_and_cap_results(monkeypatch) -> None:
    from app.agent import tools_read

    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run the real-Postgres read-tool check.")

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(tools_read, "SessionLocal", factory)
    failed_user = stable_id("user:failed_debited")
    other_transaction = stable_id("transaction:pending:pending")
    try:
        transactions = await tools_read.transactions_for_user(failed_user, limit=99)
        assert len(transactions) == 10

        matching = await tools_read.transactions_for_user(
            failed_user, amount_minor=129900, status="failed", limit=10
        )
        assert len(matching) == 1
        assert matching[0].debited is True
        same_day = matching[0].created_at.date()
        on_same_day = await tools_read.transactions_for_user(
            failed_user, date_from=same_day, date_to=same_day
        )
        assert matching[0].id in {row.id for row in on_same_day}

        assert await tools_read.transaction_for_user(failed_user, other_transaction) is None
        cards = await tools_read.cards_for_user(failed_user)
        assert cards
        assert all(len(card.last4) == 4 for card in cards)
    finally:
        await engine.dispose()
