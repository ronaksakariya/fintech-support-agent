import logging
from typing import Any
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt

from app.agent.context import finish_turn
from app.agent.financials import match_key
from app.agent.guards import (
    ActionResult,
    decline_action,
    execute_action,
    preflight_action,
    record_extra_write_rejections,
    tool_result,
)
from app.agent.memory import forget_failed, remember_action, remember_read
from app.agent.planner import Clarify, DIRECT, planner_schema, propose
from app.agent.privacy import trace_id
from app.agent.replies import render
from app.agent.state import AgentState
from app.agent.tools_read import READ_TOOLS
from app.agent.verification import verified_result
from app.config import settings


log = logging.getLogger(__name__)


class CardChoiceRequired(Clarify):
    pass


def _runtime_identity(config: RunnableConfig) -> tuple[UUID, str]:
    configurable = config.get("configurable", {})
    try:
        user_id = UUID(str(configurable["user_id"]))
        thread_id = str(configurable["thread_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Graph config must contain a valid user_id and thread_id.") from exc
    return user_id, thread_id


def _tool_message(call: dict[str, Any], content: str) -> ToolMessage:
    return ToolMessage(
        content=content,
        name=str(call.get("name", "unknown")),
        tool_call_id=str(call.get("id", "")),
    )


def _action_result_message(call: dict[str, Any], result: ActionResult) -> ToolMessage:
    return _tool_message(call, tool_result(result))


def _result_text(call: dict, result: ActionResult) -> str:
    if result.code == "DECLINED":
        return "Cancelled. No changes were made."
    if call["name"] == "block_card":
        return "Your card is now blocked." if result.ok else result.message
    if result.record_id and result.code in ("APPLIED", "OPEN_COMPLAINT_EXISTS", "OPEN_TICKET_EXISTS"):
        return f"{result.message} Reference {result.record_id}"
    return result.message


def _target(plan: dict, results: dict) -> dict:
    call = plan["writes"][0].copy()
    args = {}
    if call["name"] == "block_card":
        cards = results["list_cards"]["cards"]
        selector = (plan["selector"] or "").strip().casefold()
        if "shown_cards" in plan:
            shown = plan["shown_cards"]
            if len(shown) != 1:
                raise CardChoiceRequired("Which card should I block? Please give only its last four digits.")
            if len(cards) != 1 or shown[0]["card_id"] != cards[0]["card_id"]:
                raise Clarify("Your card list changed. Please check your cards and choose again.")
            if selector and selector not in (cards[0]["last4"], cards[0]["network"].casefold()):
                raise Clarify("Please specify the last four digits of the card to block.")
        elif selector:
            if selector not in plan["question"].casefold():
                raise Clarify("Please specify the last four digits of the card to block.")
            cards = [c for c in cards if selector in (c["last4"], c["network"].casefold())]
        if len(cards) != 1:
            raise CardChoiceRequired("Which card should I block? Please give only its last four digits.")
        if plan.get("expected_card_id", cards[0]["card_id"]) != cards[0]["card_id"]:
            raise Clarify("Your card list changed. Please check your cards and choose again.")
        args["card_id"] = cards[0]["card_id"]
    else:
        args["reason"] = plan["question"]
        if call["name"] == "raise_complaint" or plan.get("ticket_payment"):
            if "get_transaction" in results:
                item = results["get_transaction"].get("transaction")
                if not item:
                    raise Clarify("I couldn’t find that transaction on this account.")
            else:
                found = results["list_transactions"]
                if found["stats"]["count"] != 1 or len(found["transactions"]) != 1:
                    raise Clarify("Please choose one matching transaction by row number or ID.")
                item = found["transactions"][0]
            filters = plan.get("target_filters", {})
            for field in ("status", "debited", "direction", "transaction_type"):
                if field in filters and item[field] != filters[field]:
                    raise Clarify(f"That payment doesn’t match the requested {field} ({filters[field]}). Please choose a row.")
            for key, field in (("merchants", "merchant"), ("categories", "category"), ("methods", "payment_method")):
                if filters.get(key) and match_key(item[field]) not in {match_key(x) for x in filters[key]}:
                    raise Clarify("That payment doesn’t match your request. Please choose a row.")
            if not filters.get("min_minor", 0) <= item["amount_minor"] <= filters.get("max_minor", 10**15):
                raise Clarify("That payment doesn’t match the requested amount. Please choose a row.")
            args["transaction_id"] = item["transaction_id"]
    call["args"] = args
    return call


def build_graph(checkpointer: BaseCheckpointSaver, *, model: BaseChatModel, inline_citations: bool = True):
    """One structured plan with at most one correction before execution. Reads, rendering and confirmed writes are deterministic."""
    planner = model.with_structured_output(planner_schema(), method="json_schema",
                                           strict=True, include_raw=True)

    async def agent(state: AgentState, config: RunnableConfig) -> dict:
        owner = str(_runtime_identity(config)[0])
        if state.get("owner", owner) != owner:
            raise ValueError("This conversation belongs to a different account.")
        update = {"owner": owner, "offered_next": False, "confirmation_text": None, "pending_write_call": None,
                  "awaiting_card_choice": False}
        try:
            plan = await propose(planner, state)
        except Clarify as exc:
            return {**update, "plan": {}, "messages": [AIMessage(content=str(exc))]}
        except (ValueError, OverflowError):
            return {**update, "plan": {}, "messages": [AIMessage(content=DIRECT["clarify"])]}
        if plan["reads"]:
            update["messages"] = [AIMessage(content="", tool_calls=plan["reads"])]
        return {**update, "plan": plan}

    def route(state: AgentState) -> str:
        if not state["plan"]:
            return "finish_turn"
        return "read_tools" if state["plan"]["reads"] else "verify"

    async def verify(state: AgentState, config: RunnableConfig) -> dict:
        plan = state["plan"]
        calls = plan["reads"]
        recent = state["messages"][-len(calls):] if calls else []
        returned = {m.tool_call_id: m for m in recent if isinstance(m, ToolMessage)}
        results, update, parts = {}, {}, []
        for call in calls:
            message = returned.get(call["id"])
            name = call["name"]
            try:
                data = verified_result(call, message)
                change = remember_read(name, data, call["args"])
                text = render(name, data, call["args"], inline_citations=inline_citations,
                              detail=None if plan["writes"] else plan.get("detail"))
                if plan.get("summary_only"):
                    change["offered_next"] = False
            except (KeyError, ValueError, TypeError, IndexError, AttributeError):
                log.warning("lookup_failed tool=%s", name)
                update.update(forget_failed(name))
                parts.append(f"I couldn’t complete the {name.replace('_', ' ')} lookup. Please retry.")
                continue
            update.update(change)
            results[name] = data
            parts.append(text)
        messages = []
        missing_policy = "search_policies" in results and not results["search_policies"]["results"]
        if plan["writes"] and len(results) == len(calls) and not missing_policy:
            user_id, thread_id = _runtime_identity(config)
            update["offered_next"] = False
            extras = plan["writes"][1:]
            if extras:
                await record_extra_write_rejections(extras, user_id=user_id, thread_id=thread_id)
                parts.append("I can handle one action at a time. Please ask for the other action separately.")
            try:
                selected = _target(plan, results)
            except CardChoiceRequired as exc:
                update["awaiting_card_choice"] = len(results["list_cards"]["cards"]) > 1
                parts.append(str(exc))
            except Clarify as exc:
                parts.append(str(exc))
            else:
                check = await preflight_action(selected["name"], selected["args"],
                                               user_id=user_id, thread_id=thread_id)
                messages.append(AIMessage(content="", tool_calls=[selected]))
                if check.ok:
                    update.update(pending_write_call=selected, confirmation_text=check.confirmation_text)
                else:
                    result = ActionResult(False, check.code, check.message, check.record_id)
                    messages.append(_action_result_message(selected, result))
                    update.update(remember_action(selected, result))
                    parts.append(_result_text(selected, result))
        elif plan["writes"]:
            parts.append("No action was taken.")
        if parts:
            messages.append(AIMessage(content="\n\n".join(parts)))
        return {**update, "messages": messages, "plan": {}}

    async def confirm(state: AgentState, config: RunnableConfig) -> dict:
        call = state["pending_write_call"]
        user_id, thread_id = _runtime_identity(config)
        if state.get("owner", str(user_id)) != str(user_id):
            raise ValueError("This conversation belongs to a different account.")
        # LangGraph replays this node on resume. No side effects before interrupt.
        confirmation_id = str(UUID(call["id"]))
        decision = interrupt({"action": call["name"], "confirmation": state["confirmation_text"],
                              "confirmation_id": confirmation_id, "args": call["args"]})
        if (not isinstance(decision, dict) or decision.get("confirmation_id") != confirmation_id
                or type(decision.get("approved")) is not bool):
            return {
                "messages": [AIMessage(content="This decision didn’t match the pending confirmation.")],
                "pending_write_call": None,
                "confirmation_text": None,
            }
        approved = decision["approved"]
        action = execute_action if approved else decline_action
        result = await action(call["name"], call["args"], user_id=user_id, thread_id=thread_id)
        update = {
            "messages": [_action_result_message(call, result), AIMessage(content=_result_text(call, result))],
            "pending_write_call": None,
            "confirmation_text": None,
        }
        if call["name"] == "block_card" and not result.ok:
            update.update(cards=[], focus="")
        if call["name"] == "block_card" and result.ok:
            update["cards"] = [dict(c, status="blocked") if c["card_id"] == call["args"]["card_id"] else c
                               for c in state.get("cards", [])]
        update.update(remember_action(call, result))
        return update

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent)
    graph.add_node("finish_turn", finish_turn)
    graph.add_node("read_tools", ToolNode(list(READ_TOOLS), handle_tool_errors="Lookup failed"))
    graph.add_node("verify", verify)
    graph.add_node("confirm", confirm)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route, ["read_tools", "verify", "finish_turn"])
    graph.add_edge("read_tools", "verify")
    graph.add_conditional_edges("verify", lambda s: "confirm" if s.get("pending_write_call") else "finish_turn",
                                ["confirm", "finish_turn"])
    graph.add_edge("confirm", "finish_turn")
    graph.add_edge("finish_turn", END)
    return graph.compile(checkpointer=checkpointer)


def graph_run_config(
    *, user_id: str, thread_id: str, callbacks: list[object] | None = None
) -> dict:
    config = {
        "configurable": {"user_id": user_id, "thread_id": thread_id},
        "recursion_limit": settings.max_tool_loops * 2 + 2,
        "metadata": {"langfuse_user_id": trace_id(user_id), "langfuse_session_id": trace_id(thread_id)},
    }
    if callbacks:
        config["callbacks"] = callbacks
    return config
