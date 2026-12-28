import json
from uuid import UUID

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime


@tool
async def block_card(card_id: UUID, *, runtime: ToolRuntime) -> str:
    """Request blocking one of the logged-in user's cards after explicit confirmation."""
    return json.dumps({"ok": False, "code": "CONFIRMATION_REQUIRED"})


@tool
async def raise_complaint(transaction_id: UUID, reason: str, *, runtime: ToolRuntime) -> str:
    """Request a complaint for one of the logged-in user's transactions after confirmation."""
    return json.dumps({"ok": False, "code": "CONFIRMATION_REQUIRED"})


@tool
async def create_ticket(reason: str, transaction_id: UUID | None = None, *, runtime: ToolRuntime) -> str:
    """Request one support ticket for this conversation after explicit confirmation."""
    return json.dumps({"ok": False, "code": "CONFIRMATION_REQUIRED"})


WRITE_TOOLS = (block_card, raise_complaint, create_ticket)
WRITE_TOOL_NAMES = {tool.name for tool in WRITE_TOOLS}
