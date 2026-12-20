"""Deal context and contact search tools."""
from langchain_core.tools import tool
from typing import Optional


@tool
async def get_deal_context(deal_id: str) -> dict:
    """Fetch deal snapshot including metadata, health, stakeholders, threads, and tasks.
    Use this to understand the current state of a deal before taking action."""
    # Tool execution is handled by the graph node which injects runtime deps
    raise NotImplementedError("Executed via graph node")


@tool
async def search_deals(query: str) -> list:
    """Search for deals by company or deal name. Returns dealId, dealName, stage, and value.
    Use this when the user mentions a company or deal by name and you need its dealId."""
    raise NotImplementedError("Executed via graph node")


@tool
async def search_contacts(query: str, deal_id: Optional[str] = None) -> list:
    """Search contacts by name, email, or company. Optionally filter by deal.
    Use this to find the right person to email or understand stakeholders."""
    raise NotImplementedError("Executed via graph node")
