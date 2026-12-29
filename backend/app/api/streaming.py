import json
from collections.abc import AsyncIterator, Mapping
from functools import lru_cache
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, ToolMessage
from langchain_groq import ChatGroq
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from langgraph.types import Command
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from app.agent.privacy import mask_sensitive_text, mask_trace
from app.agent.provider import ModelUnavailable, model_client
from app.agent.graph import build_graph, graph_run_config
from app.config import settings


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
    return model_client()


def _callbacks() -> tuple[list[CallbackHandler], Langfuse | None]:
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    if not public_key or secret_key is None or not secret_key.get_secret_value():
        return [], None
    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key.get_secret_value(),
        host=settings.langfuse_host,
        mask=mask_trace,
    )
    return [CallbackHandler(public_key=public_key)], client


def _public_confirmation(item: Any) -> dict[str, Any] | None:
    value = getattr(item, "value", item)
    if not isinstance(value, dict) or not value.get("confirmation_id"):
        return None
    args = value["args"]
    return {
        "action": value["action"],
        "confirmation": value["confirmation"],
        "confirmation_id": value["confirmation_id"],
        "args": {"card_id": args["card_id"]} if value["action"] == "block_card" else {},
    }


def _update_events(update: Any) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    if not isinstance(update, Mapping):
        return events
    interrupts = update.get("__interrupt__", [])
    if isinstance(interrupts, (list, tuple)):
        for item in interrupts:
            value = _public_confirmation(item)
            if value is not None:
                events.append(("confirmation_required", value))

    for node, node_update in update.items():
        if not isinstance(node_update, Mapping):
            continue
        for message in node_update.get("messages", []):
            if isinstance(message, AIMessage):
                if node in ("agent", "verify", "confirm") and not message.tool_calls and message.content:
                    events.append(("token", {"text": _text_content(message.content)}))
                for call in message.tool_calls:
                    names = {
                        "search_policies": "Searching company policies",
                        "get_account_balance": "Checking your balance",
                        "get_financial_summary": "Calculating your cash flow",
                        "analyze_spending": "Calculating your spending",
                        "compare_periods": "Comparing the two periods",
                        "investigate_transactions": "Investigating payments",
                        "list_transactions": "Checking your transactions",
                        "list_tickets": "Checking your support tickets",
                        "list_complaints": "Checking your complaints",
                        "get_case_status": "Checking your support request",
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
                    # Only the highest-ranked excerpt is quoted in the reply.
                    events.append(("sources", {"items": sources[:1]}))
        nested_interrupts = node_update.get("__interrupt__", [])
        if isinstance(nested_interrupts, (list, tuple)):
            for item in nested_interrupts:
                value = _public_confirmation(item)
                if value is not None:
                    events.append(("confirmation_required", value))
    return events


async def stream_agent_events(
    *, user_id: UUID, thread_id: str, message: str | None = None,
    approved: bool | None = None, confirmation_id: UUID | None = None,
) -> AsyncIterator[tuple[str, Any]]:
    """Stream public API events while keeping the graph checkpoint in PostgreSQL."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    callbacks, langfuse_client = _callbacks()
    try:
        connection_string = make_url(settings.database_url).set(drivername="postgresql").render_as_string(
            hide_password=False
        )
        async with await AsyncConnection.connect(
            connection_string, autocommit=True, prepare_threshold=0, row_factory=dict_row,
        ) as connection:
            # Serialize turns per thread across workers. The session lock releases
            # when this dedicated connection closes, including on a disconnect.
            cursor = await connection.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
                (f"demopay-chat:{thread_id}",),
            )
            if not (await cursor.fetchone())["acquired"]:
                yield "error", {"code": "thread_busy", "message": "This chat is processing another request. Try again shortly."}
                return
            checkpointer = AsyncPostgresSaver(connection)
            await checkpointer.setup()
            # The web client shows the document and section in the sources chip.
            graph = build_graph(checkpointer, model=_model(), inline_citations=False)
            config = graph_run_config(
                user_id=str(user_id), thread_id=thread_id, callbacks=callbacks
            )
            checkpoint = await graph.aget_state(config)
            if message is not None and checkpoint.interrupts:
                yield "error", {"message": "Please use the confirmation buttons to finish the pending action."}
                return
            if message is None and not checkpoint.interrupts:
                yield "error", {"code": "stale_confirmation",
                                "message": "There’s no pending action. Check your account before trying again."}
                return
            graph_input: Any
            if message is not None:
                from langchain_core.messages import HumanMessage

                graph_input = {
                    "messages": [HumanMessage(content=mask_sensitive_text(message))],
                }
            else:
                pending = checkpoint.interrupts[0].value
                if (type(approved) is not bool or confirmation_id is None
                        or not isinstance(pending, dict) or pending.get("confirmation_id") != str(confirmation_id)):
                    yield "error", {"code": "stale_confirmation",
                                    "message": "That confirmation expired. Check your account or start a new chat."}
                    return
                graph_input = Command(resume={"confirmation_id": str(confirmation_id), "approved": approved})

            async for mode, chunk in graph.astream(
                graph_input,
                config=config,
                stream_mode=["custom", "updates"],
            ):
                if mode == "custom" and isinstance(chunk, dict) and "status" in chunk:
                    yield "tool_status", {"status": chunk["status"]}
                elif mode == "updates":
                    for event_name, data in _update_events(chunk):
                        yield event_name, data
            yield "done", {"thread_id": thread_id}
    except ModelUnavailable as exc:
        yield "error", {"code": exc.code, "message": str(exc)}
    except Exception:
        yield "error", {"message": "The assistant could not complete this request."}
    finally:
        if langfuse_client is not None:
            langfuse_client.flush()
            langfuse_client.shutdown()


def encode_sse(event: str, data: Any) -> bytes:
    return _sse_event(event, data).encode("utf-8")
