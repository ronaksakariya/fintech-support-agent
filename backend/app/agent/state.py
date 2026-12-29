from typing import Any

from langgraph.graph import MessagesState


class AgentState(MessagesState):
    """Messages retained for one checkpointed support thread."""

    pending_write_call: dict[str, Any] | None
    confirmation_text: str | None
    page: dict[str, Any] | None
    complaint_page: dict[str, Any] | None
    last_list: str
    offered_next: bool
    report: dict[str, Any] | None
    selection: list[dict[str, Any]]
    plan: dict[str, Any]
    owner: str
    focus: str
    merchant: str | None
    investigation_rows: bool
    selection_count: int
    complaints: list[dict[str, str]]
    complaint_count: int
    ticket: str | None
    ticket_page: dict[str, Any] | None
    ticket_transaction_id: str | None
    last_action: dict[str, str] | None
    cards: list[dict[str, str]]
    awaiting_card_choice: bool
    recent_turns: list[dict[str, str]]
    summary: list[str]
