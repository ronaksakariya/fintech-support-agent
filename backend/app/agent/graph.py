from collections.abc import Sequence
from typing import Any
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt

from app.agent.guards import (
    ActionResult,
    decline_action,
    execute_action,
    preflight_action,
    record_extra_write_rejections,
    tool_result,
)
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.state import AgentState
from app.agent.tools_read import READ_TOOLS
from app.agent.tools_write import WRITE_TOOLS, WRITE_TOOL_NAMES
from app.config import settings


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


def build_graph(
    checkpointer: BaseCheckpointSaver,
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool] = (*READ_TOOLS, *WRITE_TOOLS),
):
    """Build the support graph with a confirmation gate around every write."""
    model_with_tools = model.bind_tools(list(tools))
    read_tool_node = ToolNode(list(READ_TOOLS))

    async def agent_node(state: AgentState) -> dict[str, list[BaseMessage]]:
        response = await model_with_tools.ainvoke(
            [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]]
        )
        return {"messages": [response]}

    def route_after_agent(state: AgentState) -> str:
        last_message = state["messages"][-1]
        if not isinstance(last_message, AIMessage) or not last_message.tool_calls:
            return END
        write_calls = [call for call in last_message.tool_calls if call["name"] in WRITE_TOOL_NAMES]
        if write_calls and state.get("write_actions_this_turn", 0) > 0:
            return "reject_additional_writes"
        if write_calls:
            return "prepare_write"
        return "read_tools"

    async def prepare_write(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        user_id, thread_id = _runtime_identity(config)
        assistant_message = state["messages"][-1]
        assert isinstance(assistant_message, AIMessage)
        calls = assistant_message.tool_calls
        selected = next(call for call in calls if call["name"] in WRITE_TOOL_NAMES)
        extras = [call for call in calls if call["id"] != selected["id"]]
        extra_writes = [call for call in extras if call["name"] in WRITE_TOOL_NAMES]
        if extra_writes:
            await record_extra_write_rejections(
                extra_writes, user_id=user_id, thread_id=thread_id
            )

        check = await preflight_action(
            selected["name"], selected["args"], user_id=user_id, thread_id=thread_id
        )
        messages = [
            _tool_message(
                call,
                "This additional request was not run. Only one write action is handled per turn; ask about it after the current action.",
            )
            for call in extras
        ]
        update: dict[str, Any] = {
            "write_actions_this_turn": 1,
            "ignored_tool_calls": extras,
        }
        if not check.ok:
            messages.insert(0, _action_result_message(selected, ActionResult(
                False, check.code, check.message, check.record_id
            )))
            update.update(
                {
                    "messages": messages,
                    "pending_write_call": None,
                    "confirmation_text": None,
                }
            )
            return update

        update.update(
            {
                "pending_write_call": selected,
                "confirmation_text": check.confirmation_text,
                "messages": messages,
            }
        )
        return update

    def route_after_prepare(state: AgentState) -> str:
        return "confirm" if state.get("pending_write_call") else "agent"

    async def confirm(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        call = state["pending_write_call"]
        if call is None:
            return {"pending_write_call": None, "confirmation_text": None}
        user_id, thread_id = _runtime_identity(config)

        # Keep interrupt() first in this node: LangGraph reruns the node on resume.
        decision = interrupt(
            {
                "action": call["name"],
                "confirmation": state["confirmation_text"],
                "args": call["args"],
            }
        )
        if isinstance(decision, dict) and decision.get("approved") is True:
            result = await execute_action(
                call["name"], call["args"], user_id=user_id, thread_id=thread_id
            )
        else:
            result = await decline_action(
                call["name"], call["args"], user_id=user_id, thread_id=thread_id
            )

        messages = [_action_result_message(call, result)]
        messages.extend(
            _tool_message(
                extra,
                "This additional request was not run. Only one write action is handled per turn; ask about it after the current action.",
            )
            for extra in state.get("ignored_tool_calls", [])
        )
        return {
            "messages": messages,
            "pending_write_call": None,
            "confirmation_text": None,
            "ignored_tool_calls": [],
            "write_actions_this_turn": 1,
        }

    async def reject_additional_writes(
        state: AgentState, config: RunnableConfig
    ) -> dict[str, Any]:
        user_id, thread_id = _runtime_identity(config)
        assistant_message = state["messages"][-1]
        assert isinstance(assistant_message, AIMessage)
        calls = assistant_message.tool_calls
        write_calls = [call for call in calls if call["name"] in WRITE_TOOL_NAMES]
        if write_calls:
            await record_extra_write_rejections(
                write_calls, user_id=user_id, thread_id=thread_id
            )
        messages = [
            _tool_message(
                call,
                "This request was not run because only one write action is allowed per turn. Please ask for it in a new turn.",
            )
            for call in calls
        ]
        return {"messages": messages}

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("read_tools", read_tool_node)
    graph.add_node("prepare_write", prepare_write)
    graph.add_node("confirm", confirm)
    graph.add_node("reject_additional_writes", reject_additional_writes)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        ["read_tools", "prepare_write", "reject_additional_writes", END],
    )
    graph.add_edge("read_tools", "agent")
    graph.add_conditional_edges("prepare_write", route_after_prepare, ["confirm", "agent"])
    graph.add_edge("confirm", "agent")
    graph.add_edge("reject_additional_writes", "agent")
    return graph.compile(checkpointer=checkpointer)


def graph_run_config(
    *, user_id: str, thread_id: str, callbacks: list[object] | None = None
) -> dict:
    config = {
        "configurable": {"user_id": user_id, "thread_id": thread_id},
        "recursion_limit": settings.max_tool_loops * 2 + 2,
        "metadata": {"langfuse_user_id": user_id, "langfuse_session_id": thread_id},
    }
    if callbacks:
        config["callbacks"] = callbacks
    return config
