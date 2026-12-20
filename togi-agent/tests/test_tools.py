"""Tests for agent tools."""
import pytest
from app.tools.registry import ALL_TOOLS, requires_approval, TOOLS_REQUIRING_APPROVAL


def test_all_tools_registered():
    assert len(ALL_TOOLS) == 15


def test_draft_email_requires_approval():
    assert requires_approval("draft_email") is True


def test_read_tools_auto_allowed():
    read_tools = ["get_deal_context", "list_tasks", "get_email_thread",
                   "get_thread_summary", "search_contacts",
                   "get_calendar_availability", "list_upcoming_meetings"]
    for tool_name in read_tools:
        assert requires_approval(tool_name) is False


def test_tool_names():
    names = {t.name for t in ALL_TOOLS}
    expected = {
        "get_deal_context", "search_deals", "search_contacts", "list_tasks",
        "get_email_thread", "get_thread_summary", "draft_email",
        "get_calendar_availability", "list_upcoming_meetings",
        "get_crm_deal", "update_deal_stage", "update_deal_properties",
        "log_crm_note", "create_crm_contact", "create_crm_task",
    }
    assert names == expected


def test_every_write_tool_requires_approval():
    writes = {"draft_email", "update_deal_stage", "update_deal_properties",
              "log_crm_note", "create_crm_contact", "create_crm_task"}
    assert TOOLS_REQUIRING_APPROVAL == writes
