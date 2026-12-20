"""Agent-specific database models (agent-prefixed tables in shared PostgreSQL)."""
import uuid
from sqlalchemy import (
    Column, String, DateTime, Text, ForeignKey, Index, JSON,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func

from app.database import Base


class AgentChatSession(Base):
    __tablename__ = "agent_chat_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), nullable=False)
    title = Column(String(255), nullable=True)
    dealId = Column(String(255), nullable=True)
    metadata_ = Column("metadata", JSONB, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("idx_agent_session_user", "userId"),
        Index("idx_agent_session_updated", "updatedAt"),
    )


class AgentChatMessage(Base):
    __tablename__ = "agent_chat_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sessionId = Column(UUID(as_uuid=True), ForeignKey("agent_chat_sessions.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(20), nullable=False)  # user/assistant/system/tool
    content = Column(Text, nullable=True)
    toolCalls = Column("tool_calls", JSONB, nullable=True)
    toolCallId = Column("tool_call_id", String(255), nullable=True)
    toolName = Column("tool_name", String(255), nullable=True)
    metadata_ = Column("metadata", JSONB, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_agent_message_session", "sessionId"),
        Index("idx_agent_message_created", "createdAt"),
    )


class AgentAction(Base):
    __tablename__ = "agent_actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sessionId = Column(UUID(as_uuid=True), ForeignKey("agent_chat_sessions.id", ondelete="CASCADE"), nullable=False)
    messageId = Column(UUID(as_uuid=True), ForeignKey("agent_chat_messages.id"), nullable=True)
    toolName = Column("tool_name", String(255), nullable=False)
    toolArgs = Column("tool_args", JSONB, nullable=False)
    status = Column(String(20), nullable=False, default="pending")  # pending/approved/rejected/executed/failed
    result = Column(JSONB, nullable=True)
    userEdits = Column("user_edits", JSONB, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolvedAt = Column("resolved_at", DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("idx_agent_action_session", "sessionId"),
        Index("idx_agent_action_status", "status"),
    )
