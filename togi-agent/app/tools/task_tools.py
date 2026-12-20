"""Task listing tools."""
from langchain_core.tools import tool
from typing import Optional


@tool
async def list_tasks(
    status: Optional[str] = None,
    deal_id: Optional[str] = None,
    title_search: Optional[str] = None,
    limit: int = 20,
) -> list:
    """List user's tasks. Each task includes: id, title, description, sourceRef (Gmail thread ID),
    dealId, source (email/meeting/manual), priorityLevel, contextReasoning.
    Use title_search to find a specific task by name.
    Status can be: not_categorized, needs_attention, pending, scheduled, completed."""
    raise NotImplementedError("Executed via graph node")
