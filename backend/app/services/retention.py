"""SEC-6 retention: purge email-derived content past its window (decision 001).

Each window is a config value (`RETENTION_*_DAYS`). Updates and deletes run in batches
of `RETENTION_BATCH_SIZE` rows, one commit per batch, so no statement locks a big table.
"""
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings

logger = structlog.get_logger()


def _run_batched(db: Session, sql: str, params: dict) -> int:
    """Run a statement containing `:lim` until it touches fewer rows than the batch size.
    Commits after each batch. Returns total rows affected."""
    limit = max(1, settings.RETENTION_BATCH_SIZE)
    total = 0
    while True:
        result = db.execute(text(sql), {**params, "lim": limit})
        db.commit()
        n = result.rowcount or 0
        total += n
        if n < limit:
            return total


def purge_model_invocations(db: Session, cutoff: datetime) -> int:
    """Null promptText/responseText on invocations older than cutoff; keep the row."""
    return _run_batched(db, """
        UPDATE model_invocations SET "promptText" = NULL, "responseText" = NULL
        WHERE id IN (
            SELECT id FROM model_invocations
            WHERE "createdAt" < :cutoff
              AND ("promptText" IS NOT NULL OR "responseText" IS NOT NULL)
            LIMIT :lim FOR UPDATE SKIP LOCKED
        )
    """, {"cutoff": cutoff})


def purge_meeting_transcripts(db: Session, cutoff: datetime) -> int:
    """Null meetings_processed.transcript older than cutoff; keep the dedup row."""
    return _run_batched(db, """
        UPDATE meetings_processed SET transcript = NULL
        WHERE id IN (
            SELECT id FROM meetings_processed
            WHERE "processedAt" < :cutoff AND transcript IS NOT NULL
            LIMIT :lim FOR UPDATE SKIP LOCKED
        )
    """, {"cutoff": cutoff})


def purge_followup_drafts(db: Session, cutoff: datetime) -> int:
    """Delete rejected, sent or superseded follow-up drafts last updated before cutoff."""
    return _run_batched(db, """
        DELETE FROM followup_drafts
        WHERE id IN (
            SELECT id FROM followup_drafts
            WHERE status IN ('rejected', 'sent', 'superseded') AND "updatedAt" < :cutoff
            LIMIT :lim FOR UPDATE SKIP LOCKED
        )
    """, {"cutoff": cutoff})


def _table_exists(db: Session, name: str) -> bool:
    return db.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": f"public.{name}"}).scalar()


def purge_agent_chat(db: Session, cutoff: datetime) -> int:
    """togi-agent chat lives in this same DB (agent_chat_* tables). Delete old messages,
    the tool actions that carry drafted content, then sessions left empty.
    Returns the number of messages deleted. No-op if the agent tables are absent."""
    if not _table_exists(db, "agent_chat_messages"):
        return 0
    # agent_actions.messageId has no ON DELETE, so actions must go first.
    _run_batched(db, """
        DELETE FROM agent_actions WHERE id IN (
            SELECT id FROM agent_actions WHERE "createdAt" < :cutoff
            LIMIT :lim FOR UPDATE SKIP LOCKED
        )
    """, {"cutoff": cutoff})
    messages = _run_batched(db, """
        DELETE FROM agent_chat_messages WHERE id IN (
            SELECT id FROM agent_chat_messages WHERE "createdAt" < :cutoff
            LIMIT :lim FOR UPDATE SKIP LOCKED
        )
    """, {"cutoff": cutoff})
    _run_batched(db, """
        DELETE FROM agent_chat_sessions WHERE id IN (
            SELECT s.id FROM agent_chat_sessions s
            WHERE s."updatedAt" < :cutoff
              AND NOT EXISTS (SELECT 1 FROM agent_chat_messages m WHERE m."sessionId" = s.id)
            LIMIT :lim FOR UPDATE SKIP LOCKED
        )
    """, {"cutoff": cutoff})
    return messages


def purge_expired_content(db: Session, now: Optional[datetime] = None) -> Dict[str, int]:
    """Run every purge with its own window. Returns rows affected per table."""
    now = now or datetime.now(timezone.utc)

    def cut(days: int) -> datetime:
        return now - timedelta(days=days)

    steps = (
        ("model_invocations", purge_model_invocations, settings.RETENTION_PROMPT_DAYS),
        ("meetings_processed", purge_meeting_transcripts, settings.RETENTION_TRANSCRIPT_DAYS),
        ("followup_drafts", purge_followup_drafts, settings.RETENTION_FOLLOWUP_DRAFT_DAYS),
        ("agent_chat_messages", purge_agent_chat, settings.RETENTION_AGENT_CHAT_DAYS),
    )
    counts: Dict[str, int] = {}
    failed = []
    for name, fn, days in steps:
        # One failing table must not leave the others unpurged.
        try:
            counts[name] = fn(db, cut(days))
        except Exception as exc:
            db.rollback()
            failed.append(name)
            logger.error("purge_step_failed", table=name, error=type(exc).__name__)
    logger.info("purge_expired_content", failed=failed, **counts)
    return counts
