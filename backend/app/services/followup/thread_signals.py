"""Thread-level email signals for Follow-up Execution (Spec 5).

All derived from `EmailProcessed` (kind='inbox' | 'sent') + `threadId` — no new tracking.
Used by the trigger sweep (staleness), the mark-sent seal, manual-follow-up detection,
and the failed-follow-up signal.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models import EmailProcessed


def has_thread_activity_since(
    db: Session, *, user_id: UUID, thread_id: Optional[str], since: datetime,
) -> bool:
    """Any processed email (inbound or sent) on the thread since `since`."""
    if not thread_id:
        return False
    return db.query(EmailProcessed.id).filter(
        EmailProcessed.userId == user_id,
        EmailProcessed.threadId == thread_id,
        EmailProcessed.processedAt >= since,
    ).first() is not None


def outbound_on_thread_since(
    db: Session, *, user_id: UUID, thread_id: Optional[str], since: datetime,
) -> Optional[EmailProcessed]:
    """Most recent user-sent email on the thread since `since` (mark-sent / manual follow-up)."""
    if not thread_id:
        return None
    return db.query(EmailProcessed).filter(
        EmailProcessed.userId == user_id,
        EmailProcessed.threadId == thread_id,
        EmailProcessed.kind == "sent",
        EmailProcessed.processedAt >= since,
    ).order_by(desc(EmailProcessed.processedAt)).first()


def counterparty_inbound_on_thread_since(
    db: Session, *, user_id: UUID, thread_id: Optional[str], since: datetime,
    counterparty: Optional[str] = None,
) -> Optional[EmailProcessed]:
    """Most recent inbound on the thread since `since` (counterparty response).
    If `counterparty` is given, best-effort filter on the From header."""
    if not thread_id:
        return None
    q = db.query(EmailProcessed).filter(
        EmailProcessed.userId == user_id,
        EmailProcessed.threadId == thread_id,
        EmailProcessed.kind == "inbox",
        EmailProcessed.processedAt >= since,
    )
    if counterparty:
        q = q.filter(EmailProcessed.from_.ilike(f"%{counterparty}%"))
    return q.order_by(desc(EmailProcessed.processedAt)).first()
