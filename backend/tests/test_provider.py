import json
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import groq
import httpx
import httpx2
import pytest
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import SecretStr

from app.agent import provider
from app.agent.graph import build_graph, graph_run_config
from app.agent.planner import Plan
from app.api.streaming import _update_events
from app.config import settings
from app.demo_bank import stable_id


def config():
    return graph_run_config(user_id=str(stable_id("user:failed_debited")), thread_id="planner-test")


async def test_real_chatgroq_client_strict_json_transport_and_verified_output(monkeypatch):
    def transport(request):
        body = json.loads(request.content)
        assert not body.get("stream") and not body.get("tools")
        assert body["model"] == "openai/gpt-oss-120b"
        assert body["reasoning_effort"] == "low"
        assert body["max_tokens"] == provider.OUTPUT_TOKENS
        response_format = body["response_format"]
        assert response_format["type"] == "json_schema"
        assert response_format["json_schema"]["strict"] is True
        schema = response_format["json_schema"]["schema"]
        for obj in (schema, schema["properties"]["filters"]):
            assert obj["additionalProperties"] is False
            assert set(obj["required"]) == set(obj["properties"])
        assert "user_id" not in json.dumps(body)
        answer = Plan(tasks=["help"]).model_dump_json()
        return httpx.Response(200, json={
            "id": "mock", "object": "chat.completion", "created": 1, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": answer}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        monkeypatch.setattr(settings, "groq_api_key", SecretStr("test-only"))
        monkeypatch.setattr(settings, "llm_model", "openai/gpt-oss-120b")
        monkeypatch.setattr(provider, "ChatGroq", lambda **kwargs: ChatGroq(**kwargs, http_async_client=client))
        graph = build_graph(InMemorySaver(), model=provider.model_client())
        events = []
        async for update in graph.astream({"messages": [HumanMessage(content="Hi")]}, config(), stream_mode="updates"):
            events.extend(_update_events(update))
        assert [t for t, _ in events] == ["token"]
        assert "check your balance" in events[0][1]["text"]
        assert "tasks" not in str(events)


@pytest.mark.parametrize(("statuses", "retry_after", "delays", "error"), [
    ((503, 200), None, [1.125], None),
    ((503, 200), "3", [3.125], None),
    ((503, 503, 503), None, [1.125, 2.125], "temporarily unavailable. Try again in this chat"),
    ((503,), "90", [], "temporarily unavailable. Try again in this chat"),
    ((500,), None, [], "could not process that question"),
])
async def test_gemini_server_errors_through_sdk(monkeypatch, statuses, retry_after, delays, error):
    pending = iter(statuses)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        status = next(pending)
        if status == 200:
            answer = Plan(tasks=["help"]).model_dump_json()
            return httpx2.Response(200, json={"candidates": [{
                "finishReason": "STOP", "content": {"role": "model", "parts": [{"text": answer}]},
            }]})
        headers = {"Retry-After": retry_after} if retry_after else {}
        return httpx2.Response(status, headers=headers, json={"error": {
            "code": status, "status": "UNAVAILABLE", "message": "private-upstream-message",
        }})

    sleep = AsyncMock()
    monkeypatch.setattr(provider, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(provider, "uniform", lambda _low, _high: 0.125)
    monkeypatch.setattr(settings, "llm_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("test-only"))
    monkeypatch.setattr(provider, "ChatGoogleGenerativeAI", partial(
        ChatGoogleGenerativeAI, client_args={"transport": httpx2.MockTransport(respond)},
    ))
    model = provider.model_client()
    graph = build_graph(InMemorySaver(), model=model)
    inputs = {"messages": [HumanMessage(content="Hi")]}
    try:
        if error is None:
            result = await graph.ainvoke(inputs, config())
            assert "check your balance" in result["messages"][-1].content
        else:
            with pytest.raises(provider.ModelUnavailable, match=error) as raised:
                await graph.ainvoke(inputs, config())
            assert raised.value.code == "provider"
            assert "private-upstream-message" not in str(raised.value)
    finally:
        await model.aclose()

    assert len(requests) == len(statuses)
    assert all(request == requests[0] for request in requests)
    assert [call.args[0] for call in sleep.await_args_list] == delays


def failure(status, delay):
    return groq.APIStatusError("busy", response=httpx.Response(
        status, request=httpx.Request("POST", "https://example.test"), headers={"retry-after": delay}
    ), body=None)


async def test_retry_is_bounded_and_streams_countdown(planner_model, monkeypatch):
    class Timer:
        async def sleep(self, delay):
            assert delay == 1
    monkeypatch.setattr(provider, "asyncio", Timer())
    model = planner_model(failure(429, "1.5"), failure(429, "1"), "help")
    graph = build_graph(InMemorySaver(), model=model)
    statuses = [event["status"] async for event in graph.astream(
        {"messages": [HumanMessage(content="Hi")]}, config(), stream_mode="custom")]
    assert len(model.turns) == 3
    assert "2s" in statuses[0] and "1s" in statuses[1]
    assert sum("1s" in status for status in statuses) == 2


@pytest.mark.parametrize(("status", "code"), [(429, "rate_limit"), (413, "context_limit"), (503, "provider")])
async def test_provider_errors_are_safe_and_skip_long_retries(planner_model, status, code):
    model = planner_model(failure(status, "90"))
    graph = build_graph(InMemorySaver(), model=model)
    with pytest.raises(provider.ModelUnavailable) as raised:
        await graph.ainvoke({"messages": [HumanMessage(content="Hi")]}, config())
    assert raised.value.code == code and len(model.turns) == 1
    assert "example.test" not in str(raised.value)


async def test_repair_shares_rate_limit_budget(planner_model, monkeypatch):
    class Timer:
        async def sleep(self, delay):
            assert delay == 1

    monkeypatch.setattr(provider, "asyncio", Timer())
    model = planner_model(failure(429, "1"), None, failure(429, "1"), failure(429, "1"))
    graph = build_graph(InMemorySaver(), model=model)
    with pytest.raises(provider.ModelUnavailable) as raised:
        await graph.ainvoke({"messages": [HumanMessage(content="balance?")]}, config())
    assert raised.value.code == "rate_limit" and len(model.turns) == 4


async def test_timeout_does_not_replay_action_or_expose_error(planner_model):
    model = planner_model(groq.APITimeoutError(request=httpx.Request("POST", "https://example.test")))
    graph = build_graph(InMemorySaver(), model=model)
    with pytest.raises(provider.ModelUnavailable) as raised:
        await graph.ainvoke({"messages": [HumanMessage(content="Create a ticket")]}, config())
    assert raised.value.code == "timeout" and len(model.turns) == 1
    assert "example.test" not in str(raised.value)


@pytest.mark.parametrize(("repair", "expected"), [
    ("help", "check your balance"),
    ("create_ticket", "couldn’t verify that action"),
    (None, "couldn’t interpret"),
])
async def test_provider_invalid_schema_uses_one_safe_repair(planner_model, caplog, repair, expected):
    rejected = groq.BadRequestError(
        "Invalid plan", response=httpx.Response(400, request=httpx.Request("POST", "https://example.test")),
        body={"error": {"code": "json_validate_failed", "failed_generation": "raw-test-marker"}},
    )
    model = planner_model(rejected, repair)
    result = await build_graph(InMemorySaver(), model=model).ainvoke(
        {"messages": [HumanMessage(content="What can you help me with?")]}, config())
    assert expected in result["messages"][-1].content.lower()
    assert len(model.turns) == 2 and "__interrupt__" not in result
    assert "raw-test-marker" not in str(model.turns) + caplog.text + str(result["messages"])
