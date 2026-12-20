"""Tool registry with approval policy."""
from app.tools.deal_tools import get_deal_context, search_deals, search_contacts
from app.tools.task_tools import list_tasks
from app.tools.email_tools import get_email_thread, get_thread_summary, draft_email
from app.tools.calendar_tools import get_calendar_availability, list_upcoming_meetings
from app.tools.crm_tools import (
    get_crm_deal,
    update_deal_stage,
    update_deal_properties,
    log_crm_note,
    create_crm_contact,
    create_crm_task,
)

# All tools available to the agent
ALL_TOOLS = [
    get_deal_context,
    search_deals,
    search_contacts,
    list_tasks,
    get_email_thread,
    get_thread_summary,
    draft_email,
    get_calendar_availability,
    list_upcoming_meetings,
    # CRM (HubSpot)
    get_crm_deal,
    update_deal_stage,
    update_deal_properties,
    log_crm_note,
    create_crm_contact,
    create_crm_task,
]

# Tools that require human approval before execution
TOOLS_REQUIRING_APPROVAL = {
    "draft_email",
    "update_deal_stage",
    "update_deal_properties",
    "log_crm_note",
    "create_crm_contact",
    "create_crm_task",
}


def requires_approval(tool_name: str) -> bool:
    return tool_name in TOOLS_REQUIRING_APPROVAL
