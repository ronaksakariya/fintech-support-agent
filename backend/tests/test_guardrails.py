from datetime import date
from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from app.agent import tools_read
from app.agent.graph import build_graph, graph_run_config
from app.agent.planner import Plan, prepare
from app.api.schemas import ResumeRequest
from app.api.streaming import _update_events
from app.rag.retrieve import PolicySearchResult


@pytest.mark.parametrize(("question", "tasks", "expected_read"), [
    ("What is my current balance?", ["get_account_balance", "block_card"], "get_account_balance"),
    ("How do I block my card?", ["search_policies", "block_card"], "search_policies"),
    ("What is the policy for dispute complaints?", ["search_policies", "raise_complaint"], "search_policies"),
    ("Explain how to block my card and open a ticket.", ["search_policies", "create_ticket"], "search_policies"),
    ("Show my balance and block my account.", ["get_account_balance", "block_card"], "get_account_balance"),
    ("4161", ["list_cards", "block_card"], "list_cards"),
    ("Show my pending tickets. Please don't open a ticket.", ["list_tickets", "create_ticket"], "list_tickets"),
    ("Show my balance. The phrase “open a ticket” is just an example.",
     ["get_account_balance", "create_ticket"], "get_account_balance"),
    ("Check for duplicate charges and help me complain if necessary.",
     ["investigate_transactions", "raise_complaint"], "investigate_transactions"),
])
def test_read_only_turn_keeps_reads_but_discards_unrequested_write(question, tasks, expected_read):
    prepared = prepare(Plan(tasks=tasks), question, {}, date(2026, 1, 2))
    assert prepared["writes"] == []
    assert [call["name"] for call in prepared["reads"]] == [expected_read]


def test_resume_requires_a_boolean_and_an_action_id():
    payload = {"thread_id": "demo-thread", "confirmation_id": "b732fbb8-ca4b-4916-a154-0d406376cda9"}
    assert ResumeRequest.model_validate({**payload, "approved": False}).approved is False
    for invalid in ("true", 1, None):
        with pytest.raises(ValidationError):
            ResumeRequest.model_validate({**payload, "approved": invalid})
    with pytest.raises(ValidationError):
        ResumeRequest.model_validate({"thread_id": "demo-thread", "approved": True})


@pytest.mark.parametrize(("question", "model_response"), [
    ("How do I block my card?", "block_card"),
    ("How do I block my card?", "help"),
    ("How do I block my card in the Meridian app?", "block_card"),
    ("What are the steps to block a lost card?", "clarify"),
])
async def test_card_blocking_instructions_are_read_only_and_cited(
        monkeypatch, planner_model, question, model_response):
    source = PolicySearchResult("Card Blocking, Lost Cards, and Replacement", "Blocking a card", uuid4(),
                                "Once a customer confirms a block request, the card status changes to blocked.", 0.9)
    unrelated = PolicySearchResult(source.document_title, "Damaged cards", uuid4(), "Replacement costs Rs. 150.", 0.95)

    async def retrieve(query):
        return [unrelated, source]

    monkeypatch.setattr(tools_read, "retrieve_policies", retrieve)
    model = planner_model(model_response)
    graph = build_graph(InMemorySaver(), model=model, inline_citations=False)
    events = []
    async for chunk in graph.astream(
            {"messages": [HumanMessage(content=question)]},
            graph_run_config(user_id=str(uuid4()), thread_id=str(uuid4())), stream_mode="updates"):
        events.extend(_update_events(chunk))

    assert [name for name, _ in events] == ["tool_status", "sources", "token"]
    sources = events[1][1]["items"]
    assert len(sources) == 1 and sources[0]["section_title"] == "Blocking a card"
    reply = events[2][1]["text"]
    assert "1. In chat, ask" in reply
    assert "last four digits" in reply
    assert "select **Block card**" in reply
    assert model.turns == []
