import os
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr
from langchain_core.messages import ToolMessage
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent import guards, tools_read
from app.api import demo_sessions, dependencies, routes, streaming
from app.api.rate_limit import clear_rate_limit_state
from app.api.demo_sessions import purge_expired
from app.config import settings
from app.demo_bank import stable_id
from app.main import app
from app.models import AuditLog, Card, Transaction, User


@pytest.fixture
async def api_database(monkeypatch):
    database_url = os.environ.get("TEST_DATABASE_URL") or settings.database_url
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql("SELECT 1")
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL is unavailable for API checks: {exc}")

    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dependencies, "SessionLocal", factory)
    monkeypatch.setattr(tools_read, "SessionLocal", factory)
    monkeypatch.setattr(guards, "SessionLocal", factory)
    monkeypatch.setattr(settings, "jwt_secret", SecretStr("spec-five-test-secret-32-bytes-long"))
    monkeypatch.setattr(settings, "api_message_max_chars", 4000)
    monkeypatch.setattr(settings, "api_rate_limit_per_minute", 30)
    await clear_rate_limit_state()

    template_id = stable_id("user:failed_debited")
    async with factory() as session:
        template = await session.get(User, template_id)
        if template is None:
            pytest.fail("Seed the test database before running the API suite")
    visitor_ids = []

    def new_visitor_id():
        visitor_ids.append(uuid4())
        return visitor_ids[-1]

    monkeypatch.setattr(demo_sessions, "uuid4", new_visitor_id)
    try:
        yield {"factory": factory, "user_id": template_id}
    finally:
        async with factory() as session:
            async with session.begin():
                # Never clean up another caller's demo, even on a shared test server.
                visitors = await session.scalars(select(User).where(User.id.in_(visitor_ids)))
                for visitor in visitors:
                    await session.delete(visitor)
        await clear_rate_limit_state()
        await engine.dispose()


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_demo_login_me_and_authentication(api_database):
    async with await _client() as client:
        users = await client.get("/demo-users")
        assert any(user["id"] == str(api_database["user_id"]) for user in users.json())

        login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
        assert login.status_code == 200
        token_data = login.json()
        assert token_data["expires_in"] == settings.jwt_expire_minutes * 60

        me_response = await client.get(
            "/me", headers={"Authorization": f"Bearer {token_data['access_token']}"}
        )
        assert me_response.status_code == 200
        assert me_response.json()["id"] != str(api_database["user_id"])
        assert me_response.json()["profile"] == "Salaried employee"
        assert me_response.json()["balance_minor"] > 0
        assert len(me_response.json()["recent_transactions"]) == 10
        assert me_response.json()["recent_transactions"][0]["category"] == "Food & Dining"
        assert me_response.json()["cards"][0]["last4"] == "4111"
        assert me_response.json()["recent_transactions"][0]["merchant"] == "Metro Foods"
        assert (await client.get("/me")).status_code == 401
        assert (
            await client.get("/me", headers={"Authorization": "Bearer not-a-jwt"})
        ).status_code == 401
        assert (await client.post("/auth/demo-login", json={"user_id": str(uuid4())})).status_code == 401


@pytest.mark.asyncio
async def test_chat_stream_resume_ownership_and_limits(api_database, monkeypatch):
    calls = []

    async def fake_stream_agent_events(**kwargs):
        calls.append(kwargs)
        yield "token", {"text": "Hello"}
        yield "done", {"thread_id": kwargs["thread_id"]}

    monkeypatch.setattr(routes, "stream_agent_events", fake_stream_agent_events)
    async with await _client() as client:
        token = (await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        started = await client.post("/chat/stream", json={"message": "Hi"}, headers=headers)
        assert started.status_code == 200
        assert "event: token" in started.text
        assert "event: done" in started.text
        thread_id = calls[0]["thread_id"]
        visitor = (await client.get("/me", headers=headers)).json()
        assert thread_id.startswith(f"{visitor['id']}:")
        assert str(calls[0]["user_id"]) == visitor["id"]
        assert (await client.post(
            "/chat/resume", json={"thread_id": thread_id, "approved": True}, headers=headers
        )).status_code == 200

        other_thread = f"{uuid4()}:{uuid4()}"
        forbidden = await client.post(
            "/chat/resume", json={"thread_id": other_thread, "approved": True}, headers=headers
        )
        assert forbidden.status_code == 403
        too_long = await client.post(
            "/chat/stream", json={"message": "x" * 4001}, headers=headers
        )
        assert too_long.status_code == 413


@pytest.mark.asyncio
async def test_chat_rate_limit_is_per_user(api_database, monkeypatch):
    calls = 0

    async def fake_stream_agent_events(**kwargs):
        nonlocal calls
        calls += 1
        yield "done", {"thread_id": kwargs["thread_id"]}

    monkeypatch.setattr(routes, "stream_agent_events", fake_stream_agent_events)
    monkeypatch.setattr(settings, "api_rate_limit_per_minute", 1)
    async with await _client() as client:
        token = (await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.post("/chat/stream", json={"message": "one"}, headers=headers)).status_code == 200
        assert (await client.post("/chat/stream", json={"message": "two"}, headers=headers)).status_code == 429
    assert calls == 1


def test_sensitive_message_patterns_are_masked():
    masked = streaming.mask_sensitive_text(
        "My card 4111 1111 1111 1111 and OTP is 123456 should stay private."
    )
    assert "4111" not in masked
    assert "123456" not in masked
    assert "[CARD NUMBER REDACTED]" in masked
    assert "OTP [REDACTED]" in masked


def test_policy_tool_updates_emit_source_citations():
    source = {
        "document_title": "Fees",
        "section_title": "ATM withdrawals",
        "chunk_id": str(uuid4()),
        "content": "Details",
    }
    events = streaming._update_events(
        {
            "read_tools": {
                "messages": [
                    ToolMessage(
                        name="search_policies",
                        tool_call_id="policy-search",
                        content=json.dumps({"results": [source]}),
                    )
                ]
            }
        }
    )
    assert events == (
        [
            (
                "sources",
                {
                    "items": [
                        {
                            "document_title": "Fees",
                            "section_title": "ATM withdrawals",
                            "chunk_id": source["chunk_id"],
                        }
                    ]
                },
            )
        ]
    )


@pytest.mark.asyncio
async def test_api_stream_pauses_for_confirmation_and_resumes(api_database, monkeypatch):
    class FakeModel:
        def __init__(self):
            self.calls = 0

        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            from langchain_core.messages import AIMessage

            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "block_card",
                            "args": {"card_id": str(api_database["card_id"])},
                            "id": "api-block-card",
                        }
                    ],
                )
            return AIMessage(content="Your card is now blocked.")

    model = FakeModel()
    monkeypatch.setattr(streaming, "_model", lambda: model)
    async with await _client() as client:
        token = (await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        visitor = (await client.get("/me", headers=headers)).json()
        api_database["card_id"] = UUID(visitor["cards"][0]["id"])
        first = await client.post("/chat/stream", json={"message": "Block my Visa card"}, headers=headers)
        assert first.status_code == 200
        assert "event: confirmation_required" in first.text
        assert "Block your Visa card ending 4111?" in first.text
        thread_id = first.text.split('"thread_id": "', 1)[1].split('"', 1)[0]

        resumed = await client.post(
            "/chat/resume",
            json={"thread_id": thread_id, "approved": True},
            headers=headers,
        )
        assert resumed.status_code == 200
        assert "Your card is now blocked." in resumed.text
        assert "event: done" in resumed.text

    async with api_database["factory"]() as session:
        card = await session.get(Card, api_database["card_id"])
        audit_rows = (await session.scalars(select(AuditLog).where(AuditLog.thread_id == thread_id))).all()
    assert card.status == "blocked"
    assert [row.result for row in audit_rows] == [f"APPLIED:{api_database['card_id']}"]
    async with await _client() as client:
        assert (await client.post("/auth/demo-reset", headers=headers)).status_code == 200
    async with api_database["factory"]() as session:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table} WHERE thread_id = :thread"),
                                        {"thread": thread_id}) == 0


@pytest.mark.asyncio
async def test_visitor_isolation_reset_and_expiry(api_database):
    async with await _client() as client:
        async def login():
            login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
            auth = {"Authorization": f"Bearer {login.json()['access_token']}"}
            return auth, (await client.get("/me", headers=auth)).json()

        auth_a, a = await login()
        auth_b, b = await login()
        assert a["id"] != b["id"]
        assert a["cards"][0]["id"] != b["cards"][0]["id"]
        assert a["recent_transactions"][0]["id"] != b["recent_transactions"][0]["id"]
        assert len((await client.get("/demo-users")).json()) == 10
        assert (await client.post("/auth/demo-login", json={"user_id": a["id"]})).status_code == 401
        assert (await client.post("/auth/demo-reset")).status_code == 401
        assert (await client.post("/chat/stream", json={
            "thread_id": f"{a['id']}:{uuid4()}", "message": "hello"
        }, headers=auth_b)).status_code == 403
        blocked = await guards.execute_action(
            "block_card", {"card_id": a["cards"][0]["id"]}, user_id=UUID(a["id"]), thread_id=str(uuid4())
        )
        assert blocked.ok
        assert (await client.get("/me", headers=auth_a)).json()["cards"][0]["status"] == "blocked"
        assert (await client.get("/me", headers=auth_b)).json() == b
        reset = await client.post("/auth/demo-reset", headers=auth_a)
        assert reset.status_code == 200
        assert (await client.get("/me", headers=auth_a)).status_code == 401
        fresh_auth = {"Authorization": f"Bearer {reset.json()['access_token']}"}
        fresh = (await client.get("/me", headers=fresh_auth)).json()
        assert fresh["id"] != a["id"]
        assert fresh["cards"][0]["status"] == "active"
        assert fresh["balance_minor"] == a["balance_minor"]
        assert fresh["recent_transactions"][0]["created_at"] == a["recent_transactions"][0]["created_at"]
        async with api_database["factory"]() as db:
            assert await db.get(User, UUID(a["id"])) is None
            assert await db.get(Card, UUID(a["cards"][0]["id"])) is None
            visitor = await db.get(User, UUID(fresh["id"]))
            visitor.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
            assert (await client.get("/me", headers=fresh_auth)).status_code == 401
            assert await purge_expired(db) >= 1
            assert await db.get(Transaction, UUID(fresh["recent_transactions"][0]["id"])) is None
        assert (await client.get("/me", headers=auth_b)).json() == b
