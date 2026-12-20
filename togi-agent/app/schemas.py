"""Pydantic request/response models for agent API."""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel


# --- Requests ---

class ChatMessageRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    context: Optional[dict] = None  # {active_deal_id, active_view}


class ApproveActionRequest(BaseModel):
    action_id: str
    decision: str  # approved / rejected / edited
    edits: Optional[dict] = None


# --- Responses ---

class ChatSessionResponse(BaseModel):
    id: str
    title: Optional[str] = None
    deal_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ChatMessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: Optional[str] = None
    tool_calls: Optional[list] = None
    tool_call_id: Optional[str] = None
    tool_name: Optional[str] = None
    metadata: Optional[dict] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AgentActionResponse(BaseModel):
    id: str
    session_id: str
    tool_name: str
    tool_args: dict
    status: str
    result: Optional[dict] = None
    user_edits: Optional[dict] = None
    created_at: datetime
    resolved_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# --- SSE Event Types ---
# token: {"content": "partial text"}
# tool_call: {"tool_name": "...", "tool_args": {...}}
# tool_result: {"tool_name": "...", "result": {...}}
# action_proposed: {"action_id": "...", "tool_name": "...", "tool_args": {...}}
# message_end: {"message_id": "...", "session_id": "..."}
# error: {"detail": "..."}
