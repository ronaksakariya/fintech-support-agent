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
        assert me_response.json()["scenario"] == "Failed payment"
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
            "/chat/resume", json={"thread_id": thread_id, "confirmation_id": str(uuid4()), "approved": True}, headers=headers
        )).status_code == 200

        other_thread = f"{uuid4()}:{uuid4()}"
        forbidden = await client.post(
            "/chat/resume", json={"thread_id": other_thread, "confirmation_id": str(uuid4()), "approved": True}, headers=headers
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
async def test_api_stream_pauses_for_confirmation_and_resumes(api_database, monkeypatch, planner_model):
    model = planner_model("block_card")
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
            json={"thread_id": thread_id, "confirmation_id": _event_data(first.text, "confirmation_required")["confirmation_id"],
                  "approved": True},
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


@pytest.mark.asyncio
async def test_streamed_reports_keep_page_and_require_real_approval(api_database, monkeypatch, planner_model):
    from app.rag.retrieve import PolicySearchResult

    async def retrieve(query):
        return [PolicySearchResult("Failed Payments", "Debited payments", uuid4(),
                                   "Reversal within 5 business days.", 0.94)]

    monkeypatch.setattr(tools_read, "retrieve_policies", retrieve)
    model = planner_model(
        dict(tasks=["list_transactions", "search_policies"]),
        dict(tasks=["compare_periods"], reference="categories", period="this_month", baseline="last_month",
             filters=dict(categories=["Food & Dining"])),
        dict(tasks=["search_policies"], policy_query="Failed payment"),
        dict(tasks=["get_transaction"], reference="transaction", detail="merchant"),
        "list_complaints",
        dict(tasks=["raise_complaint"], reference="transaction"),
        dict(tasks=["list_complaints"], reference="page", page=2),
        dict(tasks=["get_case_status"], reference="complaint"),
        dict(tasks=["search_policies", "raise_complaint"], reference="transaction"),
    )
    monkeypatch.setattr(streaming, "_model", lambda: model)
    async with await _client() as client:
        token = (await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        thread = None

        async def send(text):
            nonlocal thread
            result = await client.post("/chat/stream", json={"thread_id": thread, "message": text}, headers=headers)
            assert "event: done" in result.text, result.text
            thread = result.text.split('"thread_id": "', 1)[1].split('"', 1)[0]
            return result.text

        first = await send("Show me all my transactions.")
        assert "1–10 of 343" in first and "event: sources" not in first
        assert "Searching company policies" not in first
        assert "11–20 of 343" in await send("next")
        assert "21–30 of 343" in await send("yes")
        report = await send("Compare my spending on food and entertainment separately for this month "
                            "versus last month. Include percentage changes for both categories.")
        assert "Food & Dining" in report and "Entertainment & Cinema" in report
        assert "31–40 of 343" in await send("Please show me the next 10 transactions.")
        failed = await send("Find my failed debited transaction and explain when I will receive my money back with policy sources.")
        assert "Metro Foods" in failed and "5 business days" in failed
        assert failed.count("event: sources") == 1
        assert failed.count("Failed Payments") == failed.count("Debited payments") == 1
        merchant = await send("who was the merchant")
        assert "Metro Foods" in merchant and "event: sources" not in merchant
        history_request = "Show me all raised complaints."
        assert "no complaints" in await send(history_request)
        confirmation = await send("raise a complaint for this failed trans")
        assert "event: confirmation_required" in confirmation
        typed = await client.post("/chat/stream", json={"thread_id": thread, "message": "y"}, headers=headers)
        assert "confirmation buttons" in typed.text
        decision = {"thread_id": thread, "confirmation_id": _event_data(confirmation, "confirmation_required")["confirmation_id"],
                    "approved": True}
        response = await client.post("/chat/resume", json=decision, headers=headers)
        assert "Complaint raised" in response.text
        repeated = await client.post("/chat/resume", json=decision, headers=headers)
        assert "Complaint raised" in repeated.text
        reference = str(UUID(response.text.split("Reference ")[1][:36]))
        history = await send(history_request)
        assert all(term in history for term in ("Metro Foods", reference, "Open", "₹1,299.00"))
        assert "event: confirmation_required" not in history
        status = await send("What is its status?")
        assert "Open" in status and reference in status
        duplicate = await send("Raise a complaint for that failed transaction again.")
        assert "already exists" in duplicate and reference in duplicate
        assert "event: sources" not in duplicate and "event: confirmation_required" not in duplicate
        assert len(model.turns) == 9
        await client.post("/auth/demo-reset", headers=headers)


def _event_data(body: str, name: str) -> dict:
    prefix = f"event: {name}\ndata: "
    return json.loads(next(frame[len(prefix):] for frame in body.split("\n\n") if frame.startswith(prefix)))


async def test_approval_only_matches_its_pending_action(api_database, monkeypatch, planner_model):
    import asyncio

    monkeypatch.setattr(streaming, "_model", lambda: planner_model("block_card"))
    async with await _client() as client:
        login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        first = await client.post("/chat/stream", json={"message": "Block my card"}, headers=headers)
        thread = _event_data(first.text, "done")["thread_id"]
        old = _event_data(first.text, "confirmation_required")["confirmation_id"]

        async def resume(confirmation_id, approved):
            return await client.post("/chat/resume", json={
                "thread_id": thread, "confirmation_id": confirmation_id, "approved": approved,
            }, headers=headers)

        cancelled = await resume(old, False)
        assert "Cancelled" in cancelled.text
        assert _event_data(cancelled.text, "done")["confirmation_status"] == "declined"
        second = await client.post("/chat/stream", json={"message": "Block my card", "thread_id": thread},
                                   headers=headers)
        current = _event_data(second.text, "confirmation_required")["confirmation_id"]
        assert current != old
        assert (await resume(current, "true")).status_code == 422
        assert _event_data((await resume(old, True)).text, "error")["code"] == "stale_confirmation"
        me = (await client.get("/me", headers=headers)).json()
        assert me["cards"][0]["status"] == "active"
        results = await asyncio.gather(resume(current, True), resume(current, True))
        assert any("Your card is now blocked." in result.text for result in results)
        assert (await client.get("/me", headers=headers)).json()["cards"][0]["status"] == "blocked"

    async with api_database["factory"]() as session:
        outcomes = (await session.scalars(select(AuditLog.result).where(AuditLog.thread_id == thread))).all()
    assert sorted(outcomes) == sorted(["DECLINED", f"APPLIED:{me['cards'][0]['id']}"])


async def test_synthetic_passcode_is_masked_before_checkpoint_and_never_reaches_model(
        api_database, monkeypatch, planner_model, caplog):
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from app.agent.cli import _psycopg_connection_string
    from app.agent.graph import build_graph, graph_run_config

    model = planner_model()
    monkeypatch.setattr(streaming, "_model", lambda: model)
    async with await _client() as client:
        login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        response = await client.post("/chat/stream", json={"message": "My verification code is 123987"}, headers=headers)
    thread = _event_data(response.text, "done")["thread_id"]
    async with AsyncPostgresSaver.from_conn_string(_psycopg_connection_string()) as saver:
        state = await build_graph(saver, model=model).aget_state(
            graph_run_config(user_id=thread.split(":", 1)[0], thread_id=thread))
    assert not model.turns
    assert "never share" in response.text
    assert "123987" not in response.text + caplog.text + str(state.values)
    assert "[REDACTED]" in state.values["messages"][0].content


@pytest.mark.parametrize("commit_first", [False, True])
async def test_recovers_approval_response_loss(api_database, monkeypatch, planner_model, commit_first):
    from app.agent import graph as agent_graph
    from app.models import Complaint

    model = planner_model(dict(tasks=["raise_complaint"], filters={"status": "failed", "debited": True}),
                          "list_complaints")
    monkeypatch.setattr(streaming, "_model", lambda: model)
    async with await _client() as client:
        login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        pending = await client.post("/chat/stream", json={
            "message": "Raise a complaint for my failed debited transaction.",
        }, headers=headers)
        key = {"thread_id": _event_data(pending.text, "done")["thread_id"],
               "confirmation_id": _event_data(pending.text, "confirmation_required")["confirmation_id"]}

        async def check():
            response = await client.post("/chat/confirmation-status", json=key, headers=headers)
            assert response.status_code == 200, response.text
            return response.json()

        assert (await check())["status"] == "pending"
        unknown = await client.post("/chat/confirmation-status", json={**key, "confirmation_id": str(uuid4())},
                                    headers=headers)
        assert unknown.json()["status"] == "unknown"
        completed = agent_graph.finalize_confirmation

        async def lose_reply(*args, **kwargs):
            if commit_first:
                await completed(*args, **kwargs)
            raise RuntimeError("Synthetic connection loss")

        with monkeypatch.context() as failed_attempt:
            failed_attempt.setattr(agent_graph, "finalize_confirmation", lose_reply)
            lost = await client.post("/chat/resume", json={**key, "approved": True}, headers=headers)
            assert "event: error" in lost.text and "Complaint raised" not in lost.text

        if not commit_first:
            assert (await check())["status"] == "pending"
            final = await client.post("/chat/resume", json={**key, "approved": True}, headers=headers)
            assert "Complaint raised" in final.text
        result = await check()
        assert result["status"] == "applied" and "Complaint raised" in result["message"]

        retry = await client.post("/chat/resume", json={**key, "approved": False}, headers=headers)
        assert result["message"] in retry.text
        assert _event_data(retry.text, "done")["confirmation_status"] == "applied"
        history = await client.post("/chat/stream", json={
            "thread_id": key["thread_id"], "message": "Show my complaints.",
        }, headers=headers)
        assert "1–1 of 1" in history.text and result["message"].split("Reference ")[1] in history.text

    async with api_database["factory"]() as session:
        user_id = UUID(key["thread_id"].split(":")[0])
        complaints = (await session.scalars(select(Complaint).where(Complaint.user_id == user_id))).all()
        audits = (await session.scalars(select(AuditLog).where(AuditLog.user_id == user_id))).all()
        assert len(complaints) == len(audits) == 1
        assert str(complaints[0].id) in result["message"]


async def test_reply_retry_reuses_thread_and_checkpoint(api_database, monkeypatch, planner_model):
    from app.agent.provider import ModelUnavailable

    model = planner_model(ModelUnavailable("connection", "Test connection failure"), "get_account_balance")
    monkeypatch.setattr(streaming, "_model", lambda: model)
    async with await _client() as client:
        login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        msg = {"message": "What is my balance?", "turn_id": str(uuid4())}
        first = await client.post("/chat/stream", json=msg, headers=headers)
        thread = _event_data(first.text, "thread")["thread_id"]
        assert "Test connection failure" in first.text
        second = await client.post("/chat/stream", json=msg, headers=headers)
        assert _event_data(second.text, "done")["thread_id"] == thread
        msg["thread_id"] = thread
        third = await client.post("/chat/stream", json=msg, headers=headers)
        assert "Your current account balance" in second.text
        assert _event_data(second.text, "token") == _event_data(third.text, "token")
        assert len(model.turns) == 2
        conflict = await client.post("/chat/stream", json={**msg, "message": "Show my cards."}, headers=headers)
        assert _event_data(conflict.text, "error")["code"] == "stale_turn"


async def test_reply_retry_replays_saved_text_before_finishing_turn(api_database, monkeypatch, planner_model):
    from app.agent import graph as agent_graph

    model = planner_model("get_account_balance")
    monkeypatch.setattr(streaming, "_model", lambda: model)

    def fail_finish_turn(state):
        raise RuntimeError("Synthetic disconnect after saving reply")

    async with await _client() as client:
        login = await client.post("/auth/demo-login", json={"user_id": str(api_database["user_id"])})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        msg = {"message": "What is my balance?", "turn_id": str(uuid4())}
        with monkeypatch.context() as failed_attempt:
            failed_attempt.setattr(agent_graph, "finish_turn", fail_finish_turn)
            first = await client.post("/chat/stream", json=msg, headers=headers)
        assert "event: error" in first.text
        recovered = await client.post("/chat/stream", json=msg, headers=headers)
        assert _event_data(recovered.text, "done")["thread_id"] == _event_data(first.text, "thread")["thread_id"]
        assert recovered.text.count("Your current account balance") == 1
        assert len(model.turns) == 1


async def test_closing_chat_stream_finalizes_upstream():
    closed = False

    async def events():
        nonlocal closed
        try:
            yield "token", {"text": "Partial reply"}
            yield "done", {}
        finally:
            closed = True

    response = routes._sse_response(events())
    await anext(response.body_iterator)
    await response.body_iterator.aclose()
    assert closed
