"""SEC-11: who the feedback team may see, list-view redaction, and the access log.

A user's feedback content is visible to the team when the user is on the team allowlist
(`FEEDBACK_TEAM_USER_IDS`, i.e. internal) or opted in to prompt capture
(`users.promptCaptureOptIn`, SEC-6). Everyone else is a customer who has not opted in.
List views mask email addresses and drop bodies; the full content comes from an explicit
open, which writes an `access_log` row.
"""
import re
from typing import Any, Optional
from uuid import UUID

import structlog
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AccessLog, SuggestionFeedback, User

logger = structlog.get_logger()

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def mask_email(addr: Optional[str]) -> Optional[str]:
    """`jane.doe@acme.com` -> `j***@acme.com`."""
    if not addr or "@" not in addr:
        return addr
    local, _, domain = addr.rpartition("@")
    return f"{local[:1]}***@{domain}"


def redact_emails(text: Optional[str]) -> Optional[str]:
    """Mask every email address inside free text."""
    if not text:
        return text
    return _EMAIL_RE.sub(lambda m: mask_email(m.group(0)), text)


def _team_uuids() -> list:
    out = []
    for raw in settings.feedback_team_user_ids:
        try:
            out.append(UUID(raw))
        except ValueError:
            continue
    return out


def visible_owner_clause():
    """SQL condition on `SuggestionFeedback.userId`: owner is internal or opted in."""
    opted_in = select(User.id).where(User.promptCaptureOptIn.is_(True))
    conds = [SuggestionFeedback.userId.in_(opted_in)]
    team = _team_uuids()
    if team:
        conds.append(SuggestionFeedback.userId.in_(team))
    return or_(*conds)


def owner_visible(db: Session, owner_id: UUID) -> bool:
    """True when the team may see content owned by this user."""
    if str(owner_id).lower() in settings.feedback_team_user_ids:
        return True
    return bool(db.query(User.promptCaptureOptIn).filter(User.id == owner_id).scalar())


def log_access(db: Session, *, actor: User, subject_user_id: Optional[UUID], endpoint: str,
               resource_type: str, resource_id: Optional[Any] = None) -> None:
    """Append one access_log row (caller commits). Never logs content."""
    db.add(AccessLog(actorUserId=actor.id, subjectUserId=subject_user_id, endpoint=endpoint,
                     resourceType=resource_type, resourceId=resource_id))
    logger.info("customer_content_opened", actor=str(actor.id), subject=str(subject_user_id),
                endpoint=endpoint, resource_type=resource_type)


def redact_row(row):
    """List-view copy of a FeedbackDashboardRow: emails masked, bodies and captured
    content dropped. Returns a new row with `redacted=True`."""
    data = row.model_dump(by_alias=True)
    data["userEmail"] = mask_email(row.userEmail)
    data["title"] = redact_emails(row.title) or ""
    data["reasonText"] = redact_emails(row.reasonText)
    data["body"] = None
    data["originalSuggestion"] = None
    data["editDiff"] = {k: {} for k in row.editDiff} if row.editDiff else row.editDiff
    if data.get("email"):
        data["email"]["from"] = mask_email(row.email.from_)
    data["redacted"] = True
    return type(row).model_validate(data)
