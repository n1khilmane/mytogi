"""Sent-folder backfill + incremental update for sender_reply_history.

Backs Pass 1 Rule 1h: any domain we have replied to (sent mail to) is treated
as a known correspondent. Walking the Sent folder is the cheapest way to build
this index from existing Gmail history.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional, Set
from uuid import UUID

import structlog
from googleapiclient.discovery import Resource
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SenderReplyHistory, User

logger = structlog.get_logger()

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _extract_domains(header_value: str) -> List[str]:
    """Pull all bare domains out of a comma-separated header value (To/Cc/Bcc)."""
    if not header_value:
        return []
    domains: List[str] = []
    for match in _EMAIL_RE.finditer(header_value):
        addr = match.group(0).lower()
        if "@" in addr:
            domains.append(addr.split("@", 1)[1])
    return domains


def record_outbound(db: Session, user_id: UUID, recipient_domains: Iterable[str]) -> int:
    """Upsert one SenderReplyHistory row per unique domain.

    Returns the number of rows touched. Caller owns the commit.
    """
    seen: Set[str] = set()
    touched = 0
    now = datetime.now(timezone.utc)
    for domain in recipient_domains:
        if not domain:
            continue
        domain = domain.lower().strip()
        if not domain or domain in seen:
            continue
        seen.add(domain)

        existing = db.query(SenderReplyHistory).filter(
            SenderReplyHistory.userId == user_id,
            SenderReplyHistory.senderDomain == domain,
        ).first()
        if existing:
            existing.replyCount = (existing.replyCount or 0) + 1
            existing.lastRepliedAt = now
        else:
            db.add(SenderReplyHistory(
                userId=user_id,
                senderDomain=domain,
                firstRepliedAt=now,
                lastRepliedAt=now,
                replyCount=1,
            ))
        touched += 1
    db.flush()
    return touched


def _fetch_sent_headers(gmail: Resource, since: datetime, max_messages: int) -> Iterable[dict]:
    """Yield {to, cc} header dicts for each Sent message newer than ``since``."""
    after_ts = int(since.timestamp())
    query = f"in:sent after:{after_ts}"
    page_token: Optional[str] = None
    fetched = 0

    while fetched < max_messages:
        page_size = min(100, max_messages - fetched)
        resp = gmail.users().messages().list(
            userId="me",
            q=query,
            maxResults=page_size,
            pageToken=page_token,
        ).execute()

        messages = resp.get("messages") or []
        if not messages:
            break

        for entry in messages:
            if fetched >= max_messages:
                break
            try:
                detail = gmail.users().messages().get(
                    userId="me",
                    id=entry["id"],
                    format="metadata",
                    metadataHeaders=["To", "Cc"],
                ).execute()
            except Exception as e:
                logger.warning("sent_history_fetch_skipped", id=entry.get("id"), error=str(e))
                continue
            headers = detail.get("payload", {}).get("headers") or []
            packed = {h.get("name", "").lower(): h.get("value", "") for h in headers}
            yield {"to": packed.get("to", ""), "cc": packed.get("cc", "")}
            fetched += 1

        page_token = resp.get("nextPageToken")
        if not page_token:
            break


async def backfill_sent_history(
    db: Session,
    user_id: UUID,
    gmail: Resource,
    since: Optional[datetime] = None,
    max_messages: Optional[int] = None,
) -> int:
    """Walk the user's Sent folder, upserting one row per recipient domain.

    Marks user.sentBackfillStatus through running → complete (or failed) and
    commits at the end. Returns the number of unique domains recorded.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return 0

    if since is None:
        since = datetime.now(timezone.utc) - timedelta(days=settings.SENT_BACKFILL_DAYS)
    if max_messages is None:
        max_messages = settings.SENT_BACKFILL_MAX_MESSAGES

    user.sentBackfillStatus = "running"
    db.commit()

    unique_domains: Set[str] = set()
    user_domain = user.email.split("@", 1)[1].lower() if user.email and "@" in user.email else ""

    try:
        for headers in _fetch_sent_headers(gmail, since, max_messages):
            for domain in _extract_domains(headers["to"]) + _extract_domains(headers["cc"]):
                if domain and domain != user_domain:
                    unique_domains.add(domain)

        record_outbound(db, user_id, unique_domains)

        user.sentBackfillStatus = "complete"
        user.sentBackfillCompletedAt = datetime.now(timezone.utc)
        db.commit()
        logger.info(
            "sent_history_backfill_complete",
            user_id=str(user_id),
            unique_domains=len(unique_domains),
        )
        return len(unique_domains)
    except Exception as e:
        db.rollback()
        # Refetch to mark failed without conflicting with the rolled-back session state.
        user = db.query(User).filter(User.id == user_id).first()
        if user is not None:
            user.sentBackfillStatus = "failed"
            db.commit()
        logger.error("sent_history_backfill_failed", user_id=str(user_id), error=str(e))
        return 0
