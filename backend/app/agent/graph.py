from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from app.agent.prompts import SYSTEM_PROMPT
from app.agent.state import AgentState
from app.agent.tools_read import READ_TOOLS
from app.config import settings


def build_graph(
    checkpointer: BaseCheckpointSaver,
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool] = READ_TOOLS,
):
    """Build the read-only support graph with persistent thread checkpoints."""
    model_with_tools = model.bind_tools(list(tools))

    async def agent_node(state: AgentState) -> dict[str, list[BaseMessage]]:
        response = await model_with_tools.ainvoke(
            [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]]
        )
        return {"messages": [response]}

    def route_after_agent(state: AgentState) -> str:
        last_message = state["messages"][-1]
        if isinstance(last_message, AIMessage) and last_message.tool_calls:
            return "read_tools"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("read_tools", ToolNode(list(tools)))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_agent)
    graph.add_edge("read_tools", "agent")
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
