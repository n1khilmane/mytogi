"""LangGraph graph definition for the agent."""
import json
import structlog
from langchain_core.messages import HumanMessage, ToolMessage

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from app.agent.approval import merge_edits
from app.agent.state import AgentState
from app.agent.nodes import (
    inject_context,
    reason,
    execute,
    pause,
    respond,
    should_execute,
    after_execute,
    _execute_tool,
)

logger = structlog.get_logger()

# Build the graph
builder = StateGraph(AgentState)

# Add nodes
builder.add_node("inject_context", inject_context)
builder.add_node("reason", reason)
builder.add_node("execute", execute)
builder.add_node("pause", pause)
builder.add_node("respond", respond)

# Set entry point
builder.set_entry_point("inject_context")

# Add edges
builder.add_edge("inject_context", "reason")
builder.add_conditional_edges("reason", should_execute, {"execute": "execute", "respond": "respond"})
builder.add_conditional_edges("execute", after_execute, {"pause": "pause", "reason": "reason"})
builder.add_edge("pause", END)
builder.add_edge("respond", END)

# Compile with in-memory checkpointer for state persistence
checkpointer = MemorySaver()
agent_graph = builder.compile(checkpointer=checkpointer, interrupt_before=["pause"])


async def run_agent(
    user_message: str,
    user_id: str,
    auth_token: str,
    session_id: str,
    active_deal_id: str = None,
    active_view: str = None,
    email_subject: str = None,
    gmail_message_id: str = None,
):
    """Run the agent graph and yield events for SSE streaming."""
    config = {"configurable": {"thread_id": session_id}}

    input_state = {
        "messages": [HumanMessage(content=user_message)],
        "user_id": user_id,
        "auth_token": auth_token,
        "session_id": session_id,
        "active_deal_id": active_deal_id,
        "active_view": active_view,
        "email_subject": email_subject,
        "gmail_message_id": gmail_message_id,
        "deal_context": None,
        "pending_action": None,
        "action_status": None,
        "should_end": False,
        "system_prompt": None,
    }

    async for event in agent_graph.astream_events(input_state, config=config, version="v2"):
        kind = event.get("event")

        if kind == "on_chat_model_stream":
            chunk = event.get("data", {}).get("chunk")
            if chunk and chunk.content:
                yield {"event": "token", "data": {"content": chunk.content}}

        elif kind == "on_tool_start":
            tool_name = event.get("name", "")
            tool_input = event.get("data", {}).get("input", {})
            yield {"event": "tool_call", "data": {"tool_name": tool_name, "tool_args": tool_input}}

        elif kind == "on_tool_end":
            tool_name = event.get("name", "")
            output = event.get("data", {}).get("output", "")
            yield {"event": "tool_result", "data": {"tool_name": tool_name, "result": str(output)[:500]}}

    # Check if graph was interrupted (pending action)
    state = agent_graph.get_state(config)
    if state.values.get("action_status") == "pending":
        pending = state.values["pending_action"]
        yield {
            "event": "action_proposed",
            "data": {
                "tool_name": pending["tool_name"],
                "tool_args": pending["tool_args"],
                "session_id": session_id,
            },
        }

    yield {"event": "message_end", "data": {"session_id": session_id}}


def pending_matches(session_id: str, tool_name: str, tool_args: dict) -> bool:
    """True when the session's checkpoint is waiting on exactly this proposed call."""
    state = agent_graph.get_state({"configurable": {"thread_id": session_id}})
    pending = state.values.get("pending_action")
    return bool(pending) and pending["tool_name"] == tool_name and pending["tool_args"] == tool_args


async def resume_after_approval(
    session_id: str,
    tool_name: str,
    tool_args: dict,
    decision: str,
    user_id: str,
    auth_token: str,
    edits: dict = None,
):
    """Resume graph after human approves/rejects an action.

    `tool_name`/`tool_args` are the stored AgentAction the user saw. The checkpoint's
    pending call must be that same action, otherwise nothing runs: approving an older
    card must never execute a newer proposal. Edits were validated by the caller
    (approval.merge_edits) and are applied to the stored args only."""
    config = {"configurable": {"thread_id": session_id}}
    state = agent_graph.get_state(config)

    pending = state.values.get("pending_action")
    if not pending:
        yield {"event": "error", "data": {"detail": "No pending action found"}}
        return
    if pending["tool_name"] != tool_name or pending["tool_args"] != tool_args:
        yield {"event": "error", "data": {"detail": "This action is out of date; ask again"}}
        return

    tool_call_id = pending["tool_call_id"]
    tool_args = merge_edits(tool_name, tool_args, edits)

    if decision == "approved":
        # Execute the tool
        result = await _execute_tool(
            tool_name,
            tool_args,
            {"user_id": user_id, "auth_token": auth_token},
        )

        yield {"event": "tool_result", "data": {"tool_name": tool_name, "result": result}}

        # Resume graph with tool result
        update = {
            "messages": [ToolMessage(content=json.dumps(result, default=str), tool_call_id=tool_call_id)],
            "pending_action": None,
            "action_status": "approved",
        }
        agent_graph.update_state(config, update)

        # Continue reasoning
        async for event in agent_graph.astream_events(None, config=config, version="v2"):
            kind = event.get("event")
            if kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                if chunk and chunk.content:
                    yield {"event": "token", "data": {"content": chunk.content}}

    elif decision == "rejected":
        # Resume with rejection message
        update = {
            "messages": [ToolMessage(
                content=json.dumps({"status": "rejected", "message": "User rejected this action"}),
                tool_call_id=tool_call_id,
            )],
            "pending_action": None,
            "action_status": "rejected",
        }
        agent_graph.update_state(config, update)

        async for event in agent_graph.astream_events(None, config=config, version="v2"):
            kind = event.get("event")
            if kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                if chunk and chunk.content:
                    yield {"event": "token", "data": {"content": chunk.content}}

    yield {"event": "message_end", "data": {"session_id": session_id}}
