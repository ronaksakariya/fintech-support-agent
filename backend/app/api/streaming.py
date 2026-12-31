import json
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from langgraph.types import Command
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from app.agent.guards import ActionResult, action_result_text, confirmation_receipt, receipt_result
from app.agent.privacy import mask_sensitive_text, mask_trace
from app.agent.provider import ModelUnavailable, model_client
from app.agent.graph import build_graph, graph_run_config
from app.api.schemas import ConfirmationStatus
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
def _model() -> BaseChatModel:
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


@asynccontextmanager
async def _locked_checkpointer(thread_id: str):
    """Each thread runs at most one stream or status check at a time."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    connection_string = make_url(settings.database_url).set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    async with await AsyncConnection.connect(
        connection_string, autocommit=True, prepare_threshold=0, row_factory=dict_row,
    ) as connection:
        # Closing this dedicated connection releases the lock on disconnect.
        cursor = await connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
            (f"demopay-chat:{thread_id}",),
        )
        if not (await cursor.fetchone())["acquired"]:
            yield None
            return
        checkpointer = AsyncPostgresSaver(connection)
        await checkpointer.setup()
        yield checkpointer


def _pending_id(checkpoint) -> UUID | None:
    if not checkpoint.interrupts:
        return None
    value = checkpoint.interrupts[0].value
    if not isinstance(value, dict) or not value.get("confirmation_id"):
        return None
    return UUID(value["confirmation_id"])


def _receipt_status(result: ActionResult):
    if result.ok:
        return "applied"
    return "declined" if result.code == "DECLINED" else "not_applied"


async def get_confirmation_status(*, user_id: UUID, thread_id: str, confirmation_id: UUID) -> ConfirmationStatus:
    """Read the durable decision or verify that the exact original prompt is pending."""
    async with _locked_checkpointer(thread_id) as saver:
        if saver is None:
            return ConfirmationStatus(status="processing")
        saved = await confirmation_receipt(user_id=user_id, thread_id=thread_id, confirmation_id=confirmation_id)
        if saved:
            result = receipt_result(saved)
            return ConfirmationStatus(
                status=_receipt_status(result),
                message=action_result_text(saved.action, result),
            )
        graph = build_graph(saver, model=None)
        checkpoint = await graph.aget_state(graph_run_config(user_id=str(user_id), thread_id=thread_id))
        if checkpoint.values.get("owner") == str(user_id) and _pending_id(checkpoint) == confirmation_id:
            return ConfirmationStatus(status="pending")
        return ConfirmationStatus(status="unknown")


def _resume_decision(confirmation_id: UUID, approved: bool) -> Command:
    return Command(resume={"confirmation_id": str(confirmation_id), "approved": approved})


def _replay_turn(messages, interrupts):
    public = [m for m in messages if isinstance(m, ToolMessage) or
              (isinstance(m, AIMessage) and not m.tool_calls and m.content)]
    return _update_events({"verify": {"messages": public}, "__interrupt__": interrupts})


async def stream_agent_events(
    *, user_id: UUID, thread_id: str, message: str | None = None, turn_id: UUID | None = None,
    approved: bool | None = None, confirmation_id: UUID | None = None,
) -> AsyncGenerator[tuple[str, Any], None]:
    """Stream public events. Recovery replays a verified result from the same thread."""
    callbacks, langfuse_client = _callbacks()
    done = {"thread_id": thread_id}
    try:
        if message is not None:
            yield "thread", done
        async with _locked_checkpointer(thread_id) as saver:
            if saver is None:
                yield "error", {"code": "thread_busy", "message": "This chat is processing another request. Try again shortly."}
                return
            graph = build_graph(saver, model=_model() if message is not None else None, inline_citations=False)
            config = graph_run_config(user_id=str(user_id), thread_id=thread_id, callbacks=callbacks)
            checkpoint = await graph.aget_state(config)
            pending_id = _pending_id(checkpoint)
            graph_input: Any
            if message is None:
                if type(approved) is not bool or confirmation_id is None:
                    yield "error", {"code": "stale_confirmation",
                                    "message": "That confirmation expired. Check your account or start a new chat."}
                    return
                saved = await confirmation_receipt(user_id=user_id, thread_id=thread_id, confirmation_id=confirmation_id)
                if saved and not checkpoint.interrupts:
                    result = receipt_result(saved)
                    yield "token", {"text": action_result_text(saved.action, result)}
                    yield "done", {**done, "confirmation_status": _receipt_status(result)}
                    return
                if pending_id != confirmation_id:
                    yield "error", {"code": "stale_confirmation",
                                    "message": "That confirmation expired. Check your account or start a new chat."}
                    return
                graph_input = _resume_decision(confirmation_id, saved.approved if saved else approved)
            else:
                if "confirm" in checkpoint.next and not checkpoint.interrupts:
                    # An interrupted write may already have consumed the decision.
                    # Never advance that checkpoint under an ordinary message retry.
                    yield "error", {"code": "confirmation_unknown",
                                    "message": "Check your account for the previous action’s result before starting a new chat."}
                    return
                safe_message = mask_sensitive_text(message)
                history = checkpoint.values.get("messages", [])
                message_id = f"customer:{turn_id}" if turn_id else None
                prior = next((i for i, m in enumerate(history) if m.id == message_id), None) if message_id else None
                if prior is not None:
                    trailing = history[prior + 1:]
                    if (history[prior].content != safe_message or not isinstance(history[prior], HumanMessage)
                            or any(isinstance(m, HumanMessage) for m in trailing)):
                        yield "error", {"code": "stale_turn",
                                        "message": "This earlier question can’t be retried. Send it as a new message."}
                        return
                    # A completed node may have saved a reply before the stream
                    # reached the browser or the graph finished the turn.
                    for event_name, data in _replay_turn(trailing, checkpoint.interrupts):
                        yield event_name, data
                    if checkpoint.interrupts or not checkpoint.next:
                        yield "done", done
                        return
                    # Resume work from the persisted turn without adding a second
                    # copy of its message or re-running completed graph nodes.
                    graph_input = None
                else:
                    if checkpoint.interrupts:
                        saved = await confirmation_receipt(user_id=user_id, thread_id=thread_id,
                                                           confirmation_id=pending_id) if pending_id else None
                        if saved is None:
                            yield "error", {"message": "Please use the confirmation buttons to finish the pending action."}
                            return
                        # The account commit outlived its checkpoint. Reconcile the
                        # saved result in chat before starting a new question.
                        await graph.ainvoke(_resume_decision(pending_id, saved.approved), config, durability="sync")
                    graph_input = {"messages": [HumanMessage(content=safe_message, id=message_id)]}

            async for mode, chunk in graph.astream(
                graph_input,
                config=config,
                stream_mode=["custom", "updates"],
                durability="sync",
            ):
                if mode == "custom" and isinstance(chunk, dict) and "status" in chunk:
                    yield "tool_status", {"status": chunk["status"]}
                elif mode == "updates":
                    for event_name, data in _update_events(chunk):
                        yield event_name, data
            if message is None and confirmation_id is not None:
                saved = await confirmation_receipt(user_id=user_id, thread_id=thread_id, confirmation_id=confirmation_id)
                if saved:
                    done["confirmation_status"] = _receipt_status(receipt_result(saved))
            yield "done", done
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
