from langgraph.graph import MessagesState


class AgentState(MessagesState):
    """Messages retained for one checkpointed support thread."""
