"""Agent state definition for LangGraph."""
from typing import Annotated, Optional, Sequence
from typing_extensions import TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], add_messages]
    user_id: str
    auth_token: str
    session_id: str
    active_deal_id: Optional[str]
    active_view: Optional[str]
    email_subject: Optional[str]
    gmail_message_id: Optional[str]
    deal_context: Optional[dict]
    pending_action: Optional[dict]
    action_status: Optional[str]  # pending / approved / rejected
    should_end: bool
    system_prompt: Optional[str]  # built fresh each turn by inject_context
