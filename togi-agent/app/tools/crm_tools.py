"""HubSpot CRM tool definitions for the agent."""
from langchain_core.tools import tool
from typing import Optional


@tool
async def get_crm_deal(deal_id: str) -> dict:
    """Fetch live deal details from HubSpot CRM including current stage, amount,
    close date, owner, and last modified time. Use this to get the most up-to-date
    CRM data for a deal — as opposed to get_deal_context which returns Togi's
    internal snapshot."""
    raise NotImplementedError("Executed via graph node")


@tool
async def update_deal_stage(deal_id: str, stage_name: str) -> dict:
    """Move a deal to a new pipeline stage in HubSpot. REQUIRES USER APPROVAL.
    Provide the human-readable stage name (e.g. 'Negotiation', 'Closed Won').
    The system will resolve it to the correct HubSpot stage ID automatically.
    If the stage name is ambiguous, returns available stages for clarification."""
    raise NotImplementedError("Executed via graph node")


@tool
async def update_deal_properties(deal_id: str, properties: dict) -> dict:
    """Update deal properties in HubSpot CRM. REQUIRES USER APPROVAL.
    Allowed properties: amount, closedate (YYYY-MM-DD), dealname, description, hs_next_step.
    Example: {"amount": "50000", "closedate": "2026-04-15", "hs_next_step": "Send contract"}"""
    raise NotImplementedError("Executed via graph node")


@tool
async def log_crm_note(body: str, deal_id: Optional[str] = None,
                       contact_id: Optional[str] = None) -> dict:
    """Create a note on a deal or contact in HubSpot CRM. REQUIRES USER APPROVAL.
    At least one of deal_id or contact_id must be provided.
    Use for logging call notes, meeting summaries, or important observations about a deal."""
    raise NotImplementedError("Executed via graph node")


@tool
async def create_crm_contact(email: str, firstname: Optional[str] = None,
                              lastname: Optional[str] = None,
                              company: Optional[str] = None,
                              phone: Optional[str] = None,
                              jobtitle: Optional[str] = None) -> dict:
    """Create a new contact in HubSpot CRM. REQUIRES USER APPROVAL.
    Use when a new stakeholder is discovered in emails or meetings that should
    be tracked in CRM. If the contact already exists, returns an error."""
    raise NotImplementedError("Executed via graph node")


@tool
async def create_crm_task(subject: str, body: str,
                           due_date: Optional[str] = None,
                           priority: str = "MEDIUM",
                           deal_id: Optional[str] = None,
                           contact_id: Optional[str] = None) -> dict:
    """Create a follow-up task in HubSpot linked to a deal or contact. REQUIRES USER APPROVAL.
    Priority: HIGH, MEDIUM, or LOW. due_date in YYYY-MM-DD format.
    Use when the user needs a CRM-tracked follow-up created from a conversation or deal action."""
    raise NotImplementedError("Executed via graph node")
