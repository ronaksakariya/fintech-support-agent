import json
import re
from collections.abc import AsyncIterator, Mapping
from functools import lru_cache
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_groq import ChatGroq
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from langgraph.types import Command
from sqlalchemy.engine import make_url

from app.agent.graph import build_graph, graph_run_config
from app.config import settings

_CARD_NUMBER = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_OTP = re.compile(r"\b(?:otp|one[- ]time password)\s*(?:(?:is|:|=)\s*)?\d{4,8}\b", re.IGNORECASE)


def mask_sensitive_text(message: str) -> str:
    masked = _OTP.sub("OTP [REDACTED]", message)

    def replace_card(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        return "[CARD NUMBER REDACTED]" if 13 <= len(digits) <= 19 else match.group(0)

    return _CARD_NUMBER.sub(replace_card, masked)


def _text_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(block.get("text", "")) for block in content if isinstance(block, Mapping)
        )
    return ""


def _sse_event(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _source_results(tool_message: ToolMessage) -> list[dict[str, Any]]:
    if tool_message.name != "search_policies":
        return []
    try:
        result = json.loads(str(tool_message.content))
    except (json.JSONDecodeError, TypeError):
        return []
    sources = result.get("results", []) if isinstance(result, dict) else []
    return [
        {
            "document_title": source["document_title"],
            "section_title": source["section_title"],
            "chunk_id": source["chunk_id"],
        }
        for source in sources
        if isinstance(source, dict)
        and all(key in source for key in ("document_title", "section_title", "chunk_id"))
    ]


@lru_cache(maxsize=1)
def _model() -> ChatGroq:
    api_key = settings.groq_api_key
    if api_key is None or not api_key.get_secret_value().strip():
        raise RuntimeError("The Groq API key is not configured.")
    return ChatGroq(
        model=settings.llm_model,
        temperature=0,
        api_key=api_key.get_secret_value(),
    )


def _callbacks() -> tuple[list[CallbackHandler], Langfuse | None]:
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    if not public_key or secret_key is None or not secret_key.get_secret_value():
        return [], None
    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key.get_secret_value(),
        host=settings.langfuse_host,
    )
    return [CallbackHandler(public_key=public_key)], client


def _interrupt_value(item: Any) -> dict[str, Any] | None:
    value = getattr(item, "value", item)
    return value if isinstance(value, dict) else None


def _update_events(update: Any) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    if not isinstance(update, Mapping):
        return events
    interrupts = update.get("__interrupt__", [])
    if isinstance(interrupts, (list, tuple)):
        for item in interrupts:
            value = _interrupt_value(item)
            if value is not None:
                events.append(("confirmation_required", value))

    for node_update in update.values():
        if not isinstance(node_update, Mapping):
            continue
        for message in node_update.get("messages", []):
            if isinstance(message, AIMessage):
                for call in message.tool_calls:
                    names = {
                        "search_policies": "Searching company policies",
                        "list_transactions": "Checking your transactions",
                        "get_transaction": "Looking up the transaction",
                        "list_cards": "Checking your cards",
                        "block_card": "Preparing to block your card",
                        "raise_complaint": "Preparing your complaint",
                        "create_ticket": "Preparing your support ticket",
                    }
                    if call["name"] in names:
                        events.append(("tool_status", {"status": names[call["name"]]}))
            elif isinstance(message, ToolMessage):
                sources = _source_results(message)
                if sources:
                    events.append(("sources", {"items": sources}))
        nested_interrupts = node_update.get("__interrupt__", [])
        if isinstance(nested_interrupts, (list, tuple)):
            for item in nested_interrupts:
                value = _interrupt_value(item)
                if value is not None:
                    events.append(("confirmation_required", value))
    return events


async def stream_agent_events(
    *, user_id: UUID, thread_id: str, message: str | None = None, approved: bool | None = None
) -> AsyncIterator[tuple[str, Any]]:
    """Stream public API events while keeping the graph checkpoint in PostgreSQL."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    callbacks, langfuse_client = _callbacks()
    try:
        connection_string = make_url(settings.database_url).set(drivername="postgresql").render_as_string(
            hide_password=False
        )
        async with AsyncPostgresSaver.from_conn_string(connection_string) as checkpointer:
            await checkpointer.setup()
            graph = build_graph(checkpointer, model=_model())
            config = graph_run_config(
                user_id=str(user_id), thread_id=thread_id, callbacks=callbacks
            )
            graph_input: Any
            if message is not None:
                from langchain_core.messages import HumanMessage

                graph_input = {
                    "messages": [HumanMessage(content=mask_sensitive_text(message))],
                    "write_actions_this_turn": 0,
                }
            else:
                graph_input = Command(resume={"approved": bool(approved)})

            async for mode, chunk in graph.astream(
                graph_input,
                config=config,
                stream_mode=["messages", "updates"],
            ):
                if mode == "messages":
                    message_chunk, metadata = chunk
                    if (
                        metadata.get("langgraph_node") == "agent"
                        and isinstance(message_chunk, (AIMessage, AIMessageChunk))
                    ):
                        text = _text_content(message_chunk.content)
                        if text:
                            yield "token", {"text": text}
                elif mode == "updates":
                    for event_name, data in _update_events(chunk):
                        yield event_name, data
            yield "done", {"thread_id": thread_id}
    except Exception:
        yield "error", {"message": "The assistant could not complete this request."}
    finally:
        if langfuse_client is not None:
            langfuse_client.flush()
            langfuse_client.shutdown()


def encode_sse(event: str, data: Any) -> bytes:
    return _sse_event(event, data).encode("utf-8")
