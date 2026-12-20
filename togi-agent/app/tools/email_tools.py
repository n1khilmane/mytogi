"""Email thread and draft tools."""
from langchain_core.tools import tool
from typing import Optional


@tool
async def get_email_thread(thread_id: str) -> dict:
    """Fetch full email thread with messages, senders, and timestamps.
    Use this to understand conversation history before drafting a reply."""
    raise NotImplementedError("Executed via graph node")


@tool
async def get_thread_summary(thread_id: str) -> dict:
    """Get AI-generated thread summary with pending action.
    Faster than reading the full thread - use for quick context."""
    raise NotImplementedError("Executed via graph node")


@tool
async def draft_email(
    to: list[str],
    subject: str,
    body: str,
    thread_id: Optional[str] = None,
) -> dict:
    """Create a Gmail draft email. REQUIRES USER APPROVAL before execution.
    If thread_id is provided, creates a reply in that thread.
    The draft will appear in the user's Gmail Drafts folder for review."""
    raise NotImplementedError("Executed via graph node")
