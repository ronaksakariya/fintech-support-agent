from typing import Any

from langgraph.graph import MessagesState


class AgentState(MessagesState):
    """Messages retained for one checkpointed support thread."""

    pending_write_call: dict[str, Any] | None
    confirmation_text: str | None
    ignored_tool_calls: list[dict[str, Any]]
    write_actions_this_turn: int
