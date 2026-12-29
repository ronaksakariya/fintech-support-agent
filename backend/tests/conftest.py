import pytest


@pytest.fixture
def planner_model():
    """Script the external provider only. Real graphs, tool schemas and guards run in tests."""
    class ScriptedModel:
        def __init__(self, *responses):
            self.responses = iter(responses)
            self.turns = []

        def with_structured_output(self, schema, *, method, strict, include_raw):
            assert method == "json_schema" and strict and include_raw
            self.schema = schema
            return self

        async def ainvoke(self, messages):
            self.turns.append(messages)
            response = next(self.responses)
            if isinstance(response, Exception):
                raise response
            if isinstance(response, str):
                response = {"tasks": [response]}
            return {"raw": None, "parsed": response}

    return ScriptedModel


@pytest.fixture
async def conversation(monkeypatch):
    """Make isolated seeded chats. All calls and mutations use a disposable visitor."""
    import os
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from langchain_core.messages import HumanMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.agent import guards, tools_read
    from app.agent.graph import build_graph, graph_run_config
    from app.demo_bank import build_account
    from app.models import User

    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a disposable, migrated and seeded TEST_DATABASE_URL")
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    for mod in (guards, tools_read):
        monkeypatch.setattr(mod, "SessionLocal", factory)
    visitors = []

    async def start(model, profile="failed_debited"):
        now = datetime.now(UTC)
        uid = uuid4()
        visitors.append(uid)
        account = build_account(profile, now, visitor_id=uid, expires_at=now + timedelta(hours=1))
        async with factory.begin() as session:
            for objects in ([account[0]], *account[1:]):
                session.add_all(objects)
                await session.flush()
        graph = build_graph(InMemorySaver(), model=model)
        config = graph_run_config(user_id=str(uid), thread_id=str(uuid4()))

        async def turn(question):
            if isinstance(question, bool):
                snapshot = await graph.aget_state(config)
                pending = snapshot.interrupts[0].value
                value = Command(resume={"confirmation_id": pending["confirmation_id"], "approved": question})
            else:
                value = {"messages": [HumanMessage(content=question)]}
            return await graph.ainvoke(value, config)

        return turn, factory, uid

    try:
        yield start
    finally:
        async with factory.begin() as session:
            for uid in visitors:
                if visitor := await session.get(User, uid):
                    await session.delete(visitor)
        await engine.dispose()
