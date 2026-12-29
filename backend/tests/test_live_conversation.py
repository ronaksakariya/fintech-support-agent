"""Opt-in planner smoke test. Sends only fictional questions and bounded context to Groq."""
import asyncio
import os
import time

import httpx
import pytest
from langchain_groq import ChatGroq

from app.agent import planner, provider
from app.config import settings
from app.rag import retrieve


@pytest.mark.live_groq
@pytest.mark.skipif(os.getenv("DEMOPAY_GROQ_TEST") != "1", reason="Uses live Groq quota")
@pytest.mark.parametrize("scenario", ["ticket_history", "memory", "support"])
async def test_real_planner_with_fictional_account(monkeypatch, conversation, scenario):
    assert settings.llm_model == "openai/gpt-oss-120b"
    started = []
    limit = {"ticket_history": 8, "memory": 7, "support": 11}[scenario]

    async def budget(request):
        assert request.url.host == "api.groq.com" and request.url.scheme == "https"
        assert len(started) < limit, "Stopping before exceeding the test budget"
        if started:
            await asyncio.sleep(max(0, 20 - (time.monotonic() - started[-1])))
        started.append(time.monotonic())

    async def trace_plan(*args, **kwargs):
        proposal = await provider.request_plan(*args, **kwargs)
        if proposal:
            print({k: proposal.get(k) for k in ("tasks", "reference", "detail", "transaction_number", "period", "filters")}, flush=True)
        return proposal

    monkeypatch.setattr(planner, "request_plan", trace_plan)
    async with httpx.AsyncClient(event_hooks={"request": [budget]}, follow_redirects=False) as client:
        monkeypatch.setattr(provider, "ChatGroq", lambda **kw: ChatGroq(**kw, http_async_client=client))
        turn, db, _ = await conversation(provider.model_client())
        monkeypatch.setattr(retrieve, "SessionLocal", db)

        async def check(question, *expected):
            try:
                state = await turn(question)
            except provider.ModelUnavailable as exc:
                pytest.fail(f"Groq call {len(started)} failed ({exc.code})", pytrace=False)
            if expected:
                assert "__interrupt__" not in state
                for phrase in expected:
                    assert phrase in state["messages"][-1].content
            if not expected:
                assert "__interrupt__" in state, state["messages"][-1].content
            print("Verified turn", question, "requests used", len(started), flush=True)
            return state

        if scenario == "ticket_history":
            await check("Find my failed debited transaction", "Metro Foods")
            pending = await check("raise a tickrt for it")
            assert "Metro Foods" in pending["__interrupt__"][0].value["confirmation"]
            created = await check(True, "Support ticket created.")
            ref = created["messages"][-1].content.split("Reference ")[1]
            await check("show all tickets raised", ref, "Open", "Metro Foods")
            await check("list all trans", "1–10 of 343")
            await check("show all tickets raised", ref)
            before = len(started)
            await check("show next trans", "11–20 of 343")
            assert len(started) == before
            await check("Show transactions on my card ending 4111", "Card 4111")
            return

        if scenario == "memory":
            await check("list all cards", "4111")
            pending = await check("block that")
            assert "4111" in pending["__interrupt__"][0].value["confirmation"]
            await check(False, "Cancelled")
            await check("list all trans of lime cafe", "Lime Café")
            await check("list all trans of urban loom", "Urban Loom", "1–8 of 8")
            await check("what is toital amount", "18,824.00")
            return

        await check("Find my failed debited transaction and explain when I will receive my money back "
                    "with policy sources.", "Metro Foods", "1,299", "5 business days",
                    "Failed payments that were debited")
        await check("who was the merchant", "Metro Foods")
        pending = await check("Raise a complaint for this failed transaction.")
        assert "Metro Foods" in pending["__interrupt__"][0].value["confirmation"]
        created = await check(True, "Complaint raised.")
        ref = created["messages"][-1].content.split("Reference ")[1]
        await check("Show me all raised complaints.", ref, "Metro Foods")
        await check("What is its status?", ref, "Open")
        await check("Raise a complaint for that failed transaction again.", ref, "already exists")
        await check("Show me all my transactions.", "1–10 of 343")
        await check("Compare food and entertainment separately this month versus last month.",
                    "Food & Dining", "Entertainment & Cinema", "Change %")
        before = len(started)
        await check("Show the next 10 transactions.", "11–20 of 343")
        assert len(started) == before
