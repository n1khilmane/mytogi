"""LangGraph node functions for the agent graph."""
import json
import structlog
from datetime import datetime, timezone
from typing import Literal
from langchain_core.messages import SystemMessage, AIMessage, ToolMessage, HumanMessage

from app.agent.state import AgentState
from app.agent.prompts import SYSTEM_PROMPT, DEAL_CONTEXT_TEMPLATE
from app.services import togi_client, google_client, hubspot_client
from app.tools.registry import requires_approval, ALL_TOOLS
from app.database import ToolSessionLocal

logger = structlog.get_logger()


async def inject_context(state: AgentState) -> dict:
    """Build system prompt with current date + optional deal context. Stored separately from messages."""
    deal_context = state.get("deal_context")

    now = datetime.now(timezone.utc)
    today_str = now.strftime("%A, %B %d, %Y")  # e.g. "Sunday, March 08, 2026"
    today_iso = now.strftime("%Y-%m-%d")         # e.g. "2026-03-08"
    system_content = (
        f"## Current Date\nToday is {today_str} ({today_iso}). "
        f"Use this to resolve all relative date references (today, tomorrow, this week, next week, etc.).\n\n"
    ) + SYSTEM_PROMPT

    # Load deal context if we have an active deal
    if state.get("active_deal_id") and not deal_context:
        db = ToolSessionLocal()
        try:
            deal_context = await togi_client.get_deal_context(
                state["user_id"],
                state["active_deal_id"],
                db=db,
            )
        finally:
            db.close()

        if deal_context and not deal_context.get("error"):
            snapshot = deal_context.get("snapshot", {})
            system_content += DEAL_CONTEXT_TEMPLATE.format(
                deal_name=deal_context.get("dealName", "Unknown"),
                deal_stage=deal_context.get("dealStage", "Unknown"),
                deal_value=deal_context.get("dealValue", 0) or 0,
                snapshot_summary=json.dumps(snapshot.get("health", {}), default=str) if snapshot else "N/A",
                stakeholders=json.dumps(snapshot.get("stakeholders", []), default=str) if snapshot else "N/A",
                recent_activity=json.dumps(snapshot.get("recentActivity", [])[:3], default=str) if snapshot else "N/A",
            )

    # Inject email context when opened from Gmail extension
    email_subject = state.get("email_subject")
    gmail_message_id = state.get("gmail_message_id")
    if email_subject or gmail_message_id:
        system_content += "\n\n## Active Email Context\n"
        system_content += "The user is viewing an email in Gmail. You have context about this email.\n"
        if email_subject:
            system_content += f"Email Subject: {email_subject}\n"
        if gmail_message_id:
            system_content += f"Gmail Message ID: {gmail_message_id}\n"
        system_content += (
            "IMPORTANT: When the user asks about this email or thread, use `get_thread_summary` "
            "with the email subject to find the thread summary, or use `list_tasks` to find related tasks. "
            "Do NOT ask the user which email they mean — you already know.\n"
        )

    return {"system_prompt": system_content, "deal_context": deal_context}


async def reason(state: AgentState) -> dict:
    """Send messages to Gemini with tools. LLM decides: respond or call tool."""
    from langchain_google_genai import ChatGoogleGenerativeAI
    from app.config import settings

    llm = ChatGoogleGenerativeAI(
        model="gemini-2.5-flash",
        google_api_key=settings.GEMINI_API_KEY,
        temperature=0.3,
    )

    llm_with_tools = llm.bind_tools(ALL_TOOLS)

    # Prepend system message fresh each turn (not stored in messages to avoid add_messages duplication)
    system_prompt = state.get("system_prompt") or SYSTEM_PROMPT
    raw_messages = list(state["messages"])

    # Conversation windowing: keep last 20 messages, but adjust to avoid splitting tool call sequences
    if len(raw_messages) > 20:
        raw_messages = raw_messages[-20:]

    # Sanitize message ordering for Gemini compatibility
    raw_messages = _sanitize_messages_for_gemini(raw_messages)

    messages_with_system = [SystemMessage(content=system_prompt)] + raw_messages

    response = await llm_with_tools.ainvoke(messages_with_system)

    return {"messages": [response]}


async def execute(state: AgentState) -> dict:
    """Execute tool calls. If tool requires approval, route to pause."""
    last_message = state["messages"][-1]

    if not isinstance(last_message, AIMessage) or not last_message.tool_calls:
        return {"should_end": True}

    results = []
    for tool_call in last_message.tool_calls:
        tool_name = tool_call["name"]
        tool_args = tool_call["args"]
        tool_id = tool_call["id"]

        if requires_approval(tool_name):
            # Store pending action and interrupt
            return {
                "pending_action": {
                    "tool_name": tool_name,
                    "tool_args": tool_args,
                    "tool_call_id": tool_id,
                },
                "action_status": "pending",
            }

        # Auto-allowed tool: execute immediately
        result = await _execute_tool(tool_name, tool_args, state)
        results.append(ToolMessage(content=json.dumps(result, default=str), tool_call_id=tool_id))

    return {"messages": results}


async def pause(state: AgentState) -> dict:
    """Graph pauses here waiting for human approval. Returns current state."""
    return {}


async def respond(state: AgentState) -> dict:
    """Format final response. Terminal node."""
    return {"should_end": True}


# --- Routing functions ---

def should_execute(state: AgentState) -> Literal["execute", "respond"]:
    """Route from reason: if LLM called tools -> execute, else -> respond."""
    last_message = state["messages"][-1]
    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        return "execute"
    return "respond"


def after_execute(state: AgentState) -> Literal["pause", "reason"]:
    """Route from execute: if needs approval -> pause, else -> reason (loop)."""
    if state.get("action_status") == "pending":
        return "pause"
    return "reason"


# --- Message sanitization for Gemini ---

def _sanitize_messages_for_gemini(messages: list) -> list:
    """
    Ensure message ordering satisfies Gemini's constraints:
    1. ToolMessages must immediately follow the AIMessage that made the tool call
    2. No orphaned ToolMessages (without a preceding AIMessage with matching tool_calls)
    3. No AIMessage with tool_calls without subsequent ToolMessages
    """
    sanitized = []
    i = 0
    while i < len(messages):
        msg = messages[i]

        if isinstance(msg, ToolMessage):
            # Orphaned ToolMessage — no preceding AIMessage with tool_calls.
            # Skip it (it would cause Gemini to error).
            logger.debug("sanitize_skip_orphaned_tool_message", tool_call_id=getattr(msg, 'tool_call_id', None))
            i += 1
            continue

        if isinstance(msg, AIMessage) and msg.tool_calls:
            # Collect all expected tool_call_ids
            expected_ids = {tc["id"] for tc in msg.tool_calls}

            # Gather subsequent ToolMessages that belong to this call
            tool_msgs = []
            j = i + 1
            while j < len(messages) and isinstance(messages[j], ToolMessage):
                tool_msgs.append(messages[j])
                j += 1

            found_ids = {tm.tool_call_id for tm in tool_msgs}

            if not found_ids & expected_ids:
                # No matching ToolMessages found — drop this AIMessage (tool calls without results)
                logger.debug("sanitize_skip_ai_without_results", tool_calls=[tc["name"] for tc in msg.tool_calls])
                i = j  # skip past any unrelated ToolMessages too
                continue

            # Include the AIMessage and its matching ToolMessages
            sanitized.append(msg)
            for tm in tool_msgs:
                if tm.tool_call_id in expected_ids:
                    sanitized.append(tm)
            i = j
            continue

        sanitized.append(msg)
        i += 1

    # Final check: first message should be a HumanMessage (Gemini requires user turn first)
    if sanitized and not isinstance(sanitized[0], HumanMessage):
        # Find first HumanMessage and start from there
        for idx, m in enumerate(sanitized):
            if isinstance(m, HumanMessage):
                sanitized = sanitized[idx:]
                break
        else:
            # No HumanMessage at all — return empty (will fail gracefully upstream)
            return sanitized

    return sanitized


# --- Data cleanup helpers ---

def _humanize_deal_id(deal_id: str) -> str:
    """Convert raw deal IDs like 'deal_john_at_gmail_com' to readable names."""
    if not deal_id:
        return ""
    # Strip "deal_" prefix
    name = deal_id
    if name.startswith("deal_"):
        name = name[5:]
    # Convert _at_ back to @ and underscores to dots/spaces
    name = name.replace("_at_", "@")
    # If it looks like an email, extract the name part
    if "@" in name:
        local = name.split("@")[0]
        domain = name.split("@")[1].replace("_", ".")
        # Try to make a readable name from the local part
        readable = local.replace("_", " ").replace(".", " ").title()
        company = domain.split(".")[0].title() if "." in domain else domain
        return f"{readable} ({company})"
    # Otherwise just clean up underscores
    return name.replace("_", " ").title()


def _clean_tasks_for_display(tasks: list) -> list:
    """Clean task data for LLM consumption — humanize IDs and dates."""
    import re

    cleaned = []
    for t in tasks:
        task = dict(t)  # shallow copy

        # Humanize deal ID
        if task.get("dealId"):
            task["dealName"] = _humanize_deal_id(task["dealId"])

        # Clean up due date display
        if task.get("dueDate"):
            try:
                due_str = task["dueDate"]
                if isinstance(due_str, str):
                    due_dt = datetime.fromisoformat(due_str.replace("Z", "+00:00"))
                    now = datetime.now(timezone.utc)
                    delta = (due_dt - now).days
                    if delta < 0:
                        task["dueStatus"] = f"Overdue by {abs(delta)} day{'s' if abs(delta) != 1 else ''} ({due_dt.strftime('%b %d')})"
                    elif delta == 0:
                        task["dueStatus"] = "Due today"
                    elif delta == 1:
                        task["dueStatus"] = "Due tomorrow"
                    elif delta <= 7:
                        task["dueStatus"] = f"Due in {delta} days ({due_dt.strftime('%a')})"
                    else:
                        task["dueStatus"] = f"Due {due_dt.strftime('%b %d')}"
            except (ValueError, TypeError):
                pass

        # Remove noisy fields the LLM doesn't need
        for key in ["userId", "signalIds", "position", "sourceId", "updatedAt", "createdAt"]:
            task.pop(key, None)

        cleaned.append(task)

    return cleaned


# --- Tool execution helper ---

async def _execute_tool(tool_name: str, tool_args: dict, state: AgentState) -> dict:
    """Execute a tool with the appropriate service client."""
    user_id = state["user_id"]
    auth_token = state["auth_token"]

    db = ToolSessionLocal()
    try:
        if tool_name == "get_deal_context":
            return await togi_client.get_deal_context(
                user_id, tool_args["deal_id"], db=db
            ) or {"error": "Deal not found"}

        elif tool_name == "search_deals":
            results = await togi_client.search_deals(
                user_id, tool_args["query"], db=db
            )
            return results if results else {"message": "No deals found matching that name"}

        elif tool_name == "list_tasks":
            tasks = await togi_client.get_tasks(
                auth_token,
                user_id,
                status=tool_args.get("status"),
                deal_id=tool_args.get("deal_id"),
                title_search=tool_args.get("title_search"),
                limit=tool_args.get("limit", 20),
                db=db,
            )
            return _clean_tasks_for_display(tasks)

        elif tool_name == "search_contacts":
            return await togi_client.search_contacts(
                user_id,
                tool_args["query"],
                deal_id=tool_args.get("deal_id"),
                db=db,
            )

        elif tool_name == "get_email_thread":
            return await google_client.get_email_thread(
                user_id, tool_args["thread_id"], db
            ) or {"error": "Thread not found"}

        elif tool_name == "get_thread_summary":
            return await togi_client.get_thread_summary(
                user_id, tool_args["thread_id"], db=db
            ) or {"error": "Thread summary not found"}

        elif tool_name == "draft_email":
            return await google_client.create_gmail_draft(
                user_id,
                tool_args["to"],
                tool_args["subject"],
                tool_args["body"],
                tool_args.get("thread_id"),
                db,
            )

        elif tool_name == "get_calendar_availability":
            return await google_client.get_calendar_availability(
                user_id,
                tool_args["start_date"],
                tool_args["end_date"],
                tool_args.get("duration_minutes", 30),
                db,
            )

        elif tool_name == "list_upcoming_meetings":
            return await google_client.list_upcoming_meetings(
                user_id, tool_args.get("days", 7), db
            )

        # --- CRM (HubSpot) tools ---

        elif tool_name == "get_crm_deal":
            return await hubspot_client.get_deal(
                user_id, tool_args["deal_id"], db
            )

        elif tool_name == "update_deal_stage":
            return await hubspot_client.update_deal_stage(
                user_id, tool_args["deal_id"], tool_args["stage_name"], db
            )

        elif tool_name == "update_deal_properties":
            props = tool_args["properties"]
            if isinstance(props, str):
                props = json.loads(props)
            return await hubspot_client.update_deal_properties(
                user_id, tool_args["deal_id"], props, db
            )

        elif tool_name == "log_crm_note":
            return await hubspot_client.create_note(
                user_id, tool_args["body"],
                tool_args.get("deal_id"), tool_args.get("contact_id"), db
            )

        elif tool_name == "create_crm_contact":
            return await hubspot_client.create_contact(
                user_id, tool_args["email"],
                tool_args.get("firstname"), tool_args.get("lastname"),
                tool_args.get("company"), tool_args.get("phone"),
                tool_args.get("jobtitle"), db
            )

        elif tool_name == "create_crm_task":
            subject = tool_args.get("subject", "Follow-up task")
            body = tool_args.get("body") or subject
            return await hubspot_client.create_task(
                user_id, subject, body,
                tool_args.get("due_date"), tool_args.get("priority", "MEDIUM"),
                tool_args.get("deal_id"), tool_args.get("contact_id"), db
            )

        else:
            return {"error": f"Unknown tool: {tool_name}"}
    except Exception as e:
        logger.error("tool_execution_failed", tool=tool_name, error=str(e))
        return {"error": f"Tool execution failed: {str(e)}"}
    finally:
        db.close()
