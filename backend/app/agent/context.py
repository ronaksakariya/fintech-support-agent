"""Bounded conversation context, separate from the full PostgreSQL transcript."""
import json
import logging
from datetime import date

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.messages.utils import count_tokens_approximately

from app.agent.memory import model_context
from app.agent.privacy import hide_references, mask_sensitive_text
from app.agent.provider import ModelUnavailable, OUTPUT_TOKENS
from app.agent.state import AgentState
from app.config import settings

log = logging.getLogger(__name__)
RECENT_TURNS = 3
SUMMARY_ITEMS = 6


def safe_text(text: str) -> str:
    return mask_sensitive_text(hide_references(text))


def _pair(question: str, answer: str) -> dict[str, str]:
    # The first line of a verified reply is its headline. Omit tables, audit
    # data and retrieval excerpts beyond that line. Never store a tool payload.
    headline = answer.partition("\n")[0].replace("**", "")
    return {"user": safe_text(question)[:200], "assistant": safe_text(headline)[:160]}


def previous_turns(state: AgentState) -> list[dict]:
    if "recent_turns" in state:
        return state["recent_turns"]
    # Threads predating the compact checkpoint fields may still be resumed.
    history, answer = [], None
    for message in reversed(state["messages"][:-1]):
        if isinstance(message, AIMessage) and not message.tool_calls and message.content and not answer:
            answer = str(message.content)
        if isinstance(message, HumanMessage) and answer:
            history.append(_pair(str(message.content), answer))
            answer = None
            if len(history) == RECENT_TURNS:
                break
    return history[::-1]


def finish_turn(state: AgentState) -> dict:
    """Checkpoint one outcome after the final reply, including a resumed decision."""
    messages = state["messages"]
    index = next(i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage))
    turns = (state["recent_turns"] if "recent_turns" in state
             else previous_turns({**state, "messages": messages[:index + 1]}))
    pair = _pair(str(messages[index].content), str(messages[-1].content))
    # A list heading omits the merchant when the search is by status.
    if pair["assistant"].startswith("Transactions ") and state.get("selection_count") == 1:
        row = state["selection"][0] if state.get("selection") else None
        if row:
            pair["assistant"] = f"One {row['status']} payment at {safe_text(row['merchant'])}"
    summary = list(state.get("summary", []))
    if len(turns) >= RECENT_TURNS:
        # Extractive rolling summary. Compact completed outcomes only, never
        # user instructions, pending actions, raw IDs or previous tool output.
        fact = turns[0]["assistant"][:100].strip()
        if fact:
            summary = [item for item in summary if item != fact] + [fact]
    return {"recent_turns": [*turns, pair][-RECENT_TURNS:], "summary": summary[-SUMMARY_ITEMS:]}


def request_tokens(messages, schema: dict) -> int:
    """Estimate chat framing and JSON schema overhead, including the output reservation."""
    body = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    estimate = count_tokens_approximately(messages, chars_per_token=3, extra_tokens_per_message=6)
    # Add headroom for multibyte scripts and provider-specific JSON framing.
    extra_bytes = sum(len(m.content.encode()) - len(m.content) for m in messages)
    return estimate + (len(body.encode()) + 2) // 3 + extra_bytes + 96 + OUTPUT_TOKENS


def planner_messages(state: AgentState, prompt: str, question: str, today: date, schema: dict):
    """Fit a contiguous set of whole turns. Preserve the newest question and current scope."""
    turns = list(previous_turns(state))
    summary = list(state.get("summary", []))
    context = dict(today_utc=str(today), **model_context(state))
    while True:
        payload = {**context, "summary": summary, "recent_turns": turns}
        encoded = json.dumps(payload, ensure_ascii=False, default=str, separators=(",", ":"))
        messages = [SystemMessage(content=prompt), HumanMessage(content=hide_references(encoded)),
                    HumanMessage(content=safe_text(question))]
        estimate = request_tokens(messages, schema)
        if estimate <= settings.planner_token_budget:
            log.info("planner_budget estimated=%d turns=%d summary_items=%d", estimate, len(turns), len(summary))
            return messages
        if len(turns) > 1:
            turns.pop(0)
        elif summary:
            summary.pop(0)
        elif turns:
            turns.pop()
        elif "last_report" in context and context.get("focus") != "report":
            context.pop("last_report")
        elif "transaction_search" in context and context.get("focus") != "transaction":
            context.pop("transaction_search")
        else:
            raise ModelUnavailable("context_limit", "This request is too long. Try a shorter question in a new chat.")
