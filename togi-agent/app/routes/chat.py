"""Chat endpoints with SSE streaming."""
import json
import uuid
import structlog
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sse_starlette.sse import EventSourceResponse
from sqlalchemy.orm import Session

from app.auth import get_current_user_id, get_auth_token
from app.database import get_db
from app.schemas import ChatMessageRequest, ApproveActionRequest
from app.models import AgentChatSession, AgentChatMessage, AgentAction
from app.agent.approval import ApprovalError, merge_edits
from app.agent.graph import pending_matches, run_agent, resume_after_approval

logger = structlog.get_logger()
router = APIRouter()


@router.post("/message")
async def send_message(
    request: ChatMessageRequest,
    user_id: str = Depends(get_current_user_id),
    auth_token: str = Depends(get_auth_token),
    db: Session = Depends(get_db),
):
    """Send user message and get SSE streaming response."""
    # Get or create session
    session_id = request.session_id
    if not session_id:
        session = AgentChatSession(
            id=uuid.uuid4(),
            userId=user_id,
            title=request.message[:100],
            dealId=request.context.get("active_deal_id") if request.context else None,
        )
        db.add(session)
        db.commit()
        session_id = str(session.id)
    else:
        session = db.query(AgentChatSession).filter(
            AgentChatSession.id == session_id,
            AgentChatSession.userId == user_id,
        ).first()
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

    # Save user message
    user_msg = AgentChatMessage(
        sessionId=session_id,
        role="user",
        content=request.message,
    )
    db.add(user_msg)
    db.commit()

    context = request.context or {}

    async def event_generator():
        full_response = ""
        pending_action_data = None

        try:
            async for event in run_agent(
                user_message=request.message,
                user_id=user_id,
                auth_token=auth_token,
                session_id=session_id,
                active_deal_id=context.get("active_deal_id"),
                active_view=context.get("active_view"),
                email_subject=context.get("email_subject"),
                gmail_message_id=context.get("gmail_message_id"),
            ):
                event_type = event["event"]
                data = event["data"]

                if event_type == "token":
                    full_response += data.get("content", "")

                if event_type == "action_proposed":
                    pending_action_data = data

                yield {"event": event_type, "data": json.dumps(data)}

            # Save assistant response
            if full_response:
                assistant_msg = AgentChatMessage(
                    sessionId=session_id,
                    role="assistant",
                    content=full_response,
                )
                db.add(assistant_msg)

            # Save pending action
            if pending_action_data:
                action = AgentAction(
                    sessionId=session_id,
                    toolName=pending_action_data["tool_name"],
                    toolArgs=pending_action_data["tool_args"],
                    status="pending",
                )
                db.add(action)
                db.commit()

                yield {
                    "event": "action_proposed",
                    "data": json.dumps({
                        "action_id": str(action.id),
                        "tool_name": action.toolName,
                        "tool_args": action.toolArgs,
                    }),
                }
            else:
                db.commit()

        except Exception as e:
            logger.error("agent_error", error=str(e), session_id=session_id)
            yield {"event": "error", "data": json.dumps({"detail": str(e)})}

    return EventSourceResponse(event_generator())


@router.post("/approve-action")
async def approve_action(
    request: ApproveActionRequest,
    user_id: str = Depends(get_current_user_id),
    auth_token: str = Depends(get_auth_token),
    db: Session = Depends(get_db),
):
    """Approve/reject/edit a proposed action."""
    action = db.query(AgentAction).filter(
        AgentAction.id == request.action_id,
    ).first()

    if not action:
        raise HTTPException(status_code=404, detail="Action not found")

    # Verify session belongs to user
    session = db.query(AgentChatSession).filter(
        AgentChatSession.id == action.sessionId,
        AgentChatSession.userId == user_id,
    ).first()
    if not session:
        raise HTTPException(status_code=403, detail="Not authorized")

    if request.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'rejected'")
    try:
        merge_edits(action.toolName, action.toolArgs or {}, request.edits)
    except ApprovalError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Claim the card first: of two concurrent decisions only one leaves 'pending'.
    resolved = db.query(AgentAction).filter(
        AgentAction.id == action.id, AgentAction.status == "pending",
    ).update({
        "status": request.decision,
        "userEdits": request.edits or None,
        "resolvedAt": datetime.utcnow(),
    }, synchronize_session=False)
    db.commit()
    if not resolved:
        raise HTTPException(status_code=400, detail="Action already resolved")
    db.refresh(action)

    # A newer proposal (or an agent restart) replaced this card's call in the checkpoint.
    try:
        stale = not pending_matches(str(action.sessionId), action.toolName, action.toolArgs or {})
    except Exception:
        # Checkpoint read failed: hand the card back so the user can retry the decision.
        db.query(AgentAction).filter(AgentAction.id == action.id).update(
            {"status": "pending", "userEdits": None, "resolvedAt": None}, synchronize_session=False,
        )
        db.commit()
        raise
    if stale and request.decision == "rejected":
        # Nothing to resume: retire the card so the user can clear it.
        async def retired():
            yield {"event": "message_end", "data": json.dumps({"status": "rejected", "stale": True})}
        return EventSourceResponse(retired())
    if stale:
        # Never run something the user did not see.
        db.query(AgentAction).filter(AgentAction.id == action.id).update(
            {"status": "superseded"}, synchronize_session=False,
        )
        db.commit()
        raise HTTPException(status_code=409, detail="This action is out of date; ask the assistant again")

    async def event_generator():
        ran = False
        error = None
        try:
            async for event in resume_after_approval(
                session_id=str(action.sessionId),
                tool_name=action.toolName,
                tool_args=action.toolArgs or {},
                decision=request.decision,
                user_id=user_id,
                auth_token=auth_token,
                edits=request.edits,
            ):
                if event["event"] == "tool_result":
                    # _execute_tool reports failures as {"error": ...}, not exceptions.
                    result = event["data"].get("result")
                    if isinstance(result, dict) and "error" in result:
                        error = result
                    else:
                        ran = True
                if event["event"] == "error":
                    error = event["data"]
                yield {"event": event["event"], "data": json.dumps(event["data"])}

            # Record what actually happened: "executed" only if the tool ran.
            if request.decision == "approved":
                action.status = "executed" if ran else "failed"
                if not ran:
                    action.result = error or {"error": "not executed"}
                db.commit()

        except Exception as e:
            action.status = "failed"
            action.result = {"error": str(e)}
            db.commit()
            logger.error("action_execution_failed", error=str(e))
            yield {"event": "error", "data": json.dumps({"detail": str(e)})}

    return EventSourceResponse(event_generator())


@router.get("/history")
async def get_history(
    session_id: str = Query(...),
    limit: int = Query(50, le=100),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Get conversation history for a session."""
    session = db.query(AgentChatSession).filter(
        AgentChatSession.id == session_id,
        AgentChatSession.userId == user_id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = (
        db.query(AgentChatMessage)
        .filter(AgentChatMessage.sessionId == session_id)
        .order_by(AgentChatMessage.createdAt.desc())
        .limit(limit)
        .all()
    )
    messages.reverse()

    return [
        {
            "id": str(m.id),
            "session_id": str(m.sessionId),
            "role": m.role,
            "content": m.content,
            "tool_calls": m.toolCalls,
            "tool_name": m.toolName,
            "metadata": m.metadata_,
            "created_at": m.createdAt.isoformat() if m.createdAt else None,
        }
        for m in messages
    ]


@router.get("/sessions")
async def list_sessions(
    limit: int = Query(20, le=50),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """List user's recent chat sessions."""
    sessions = (
        db.query(AgentChatSession)
        .filter(AgentChatSession.userId == user_id)
        .order_by(AgentChatSession.updatedAt.desc())
        .limit(limit)
        .all()
    )

    return [
        {
            "id": str(s.id),
            "title": s.title,
            "deal_id": s.dealId,
            "created_at": s.createdAt.isoformat() if s.createdAt else None,
            "updated_at": s.updatedAt.isoformat() if s.updatedAt else None,
        }
        for s in sessions
    ]


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Delete a single chat session and all its messages/actions (cascade)."""
    session = db.query(AgentChatSession).filter(
        AgentChatSession.id == session_id,
        AgentChatSession.userId == user_id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    db.delete(session)
    db.commit()
    return {"status": "deleted", "session_id": session_id}


@router.delete("/sessions")
async def delete_all_sessions(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Delete all chat sessions for the current user."""
    count = db.query(AgentChatSession).filter(
        AgentChatSession.userId == user_id,
    ).delete(synchronize_session="fetch")
    db.commit()
    return {"status": "deleted", "count": count}


@router.get("/pending-actions")
async def get_pending_actions(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Get all pending actions awaiting user approval."""
    actions = (
        db.query(AgentAction)
        .join(AgentChatSession, AgentAction.sessionId == AgentChatSession.id)
        .filter(
            AgentChatSession.userId == user_id,
            AgentAction.status == "pending",
        )
        .order_by(AgentAction.createdAt.desc())
        .all()
    )

    return [
        {
            "id": str(a.id),
            "session_id": str(a.sessionId),
            "tool_name": a.toolName,
            "tool_args": a.toolArgs,
            "status": a.status,
            "created_at": a.createdAt.isoformat() if a.createdAt else None,
        }
        for a in actions
    ]
