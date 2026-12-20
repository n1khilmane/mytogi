"""Account data rights (SEC-5): erase a user and everything they own, export their account
data, and cut the Google link. HTTP-free; routes/auth.py and routes/integrations.py call in.

Erasure is derived from `Base.metadata`, so a new user-scoped table is covered without
touching this file (tests/test_account_deletion.py fails if one slips through):
- every table with a `userId` column: DELETE WHERE userId
- tables without one that hang off such a table by a CASCADE FK (subtasks, feedback_*): deleted
  through the parent; rows the user authored or uploaded on others' tickets are deleted too
- other users' rows that merely point at this user (assignee, trigger): the pointer is nulled
All of it in the caller's one transaction, children first, so it does not depend on the live
DB's ON DELETE rules."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator, Optional, Tuple

import requests
import structlog
from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base
from app.models import (
    Commitment,
    Contact,
    Context,
    Draft,
    FeedbackAttachment,
    FeedbackEvent,
    FollowupDraft,
    Task,
    User,
)

logger = structlog.get_logger()

GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_REVOKE_TIMEOUT = 10
CONFIRM_PHRASE = "DELETE MY ACCOUNT"
EXPORT_BATCH = 500

# Never leave the server in an export.
_PROFILE_SECRET_COLUMNS = {"passwordHash", "googleAccessToken", "googleRefreshToken", "hubspotApiKey"}
_EXPORT_SECTIONS = (
    ("commitments", Commitment),
    ("tasks", Task),
    ("contacts", Contact),
    ("contexts", Context),
    ("drafts", Draft),
    ("followupDrafts", FollowupDraft),
)
# Interim scope (decision 006): the export is the account data above, NOT everything we hold.
# Left out, and named in the export's `notIncluded` so it never claims to be complete. A full
# access request (GDPR art. 15) is answered by hand from these tables until the scope is decided.
EXPORT_NOT_INCLUDED = (
    "model_invocations (AI prompts and responses, which contain email content)",
    "thread_summaries, emails_processed, meetings_processed (incl. transcripts)",
    "feedback tickets, comments and suggestion_feedback you filed",
    "telemetry and UI events",
    "initiatives and people entities (project architecture)",
    "agent chat history",
)


def user_hash(user_id) -> str:
    """Stable, non-reversible id for audit logs after the user row is gone."""
    return hashlib.sha256(str(user_id).encode()).hexdigest()[:16]


def revoke_google_token(user: User) -> bool:
    """POST the refresh (else access) token to Google's revoke endpoint. Best effort: a
    failure is logged and never blocks deletion or disconnect. Returns True if Google accepted."""
    token = user.googleRefreshToken or user.googleAccessToken
    if not token:
        return False
    try:
        resp = requests.post(
            GOOGLE_REVOKE_URL, data={"token": token}, timeout=GOOGLE_REVOKE_TIMEOUT,
        )
    except requests.RequestException as exc:
        logger.warning("google_revoke_failed", user_hash=user_hash(user.id), error=type(exc).__name__)
        return False
    # 400 invalid_token = already revoked/expired at Google: nothing left to revoke.
    ok = resp.status_code in (200, 400)
    log = logger.info if ok else logger.warning
    log("google_revoke", user_hash=user_hash(user.id), status=resp.status_code)
    return ok


class GoogleRevokeError(Exception):
    """Google could not be reached or refused the revoke; the grant may still be live."""


def disconnect_google(db: Session, user: User) -> bool:
    """Revoke at Google, then null the tokens. Scan fan-outs select
    `googleAccessToken IS NOT NULL`, so this alone stops scheduled scans for the user.
    If the revoke fails the tokens are kept, so the user can retry instead of being told
    "Not Connected" while Google still lists the grant."""
    has_token = bool(user.googleRefreshToken or user.googleAccessToken)
    revoked = revoke_google_token(user)
    if has_token and not revoked:
        raise GoogleRevokeError()
    user.googleAccessToken = None
    user.googleRefreshToken = None
    user.googleTokenExpiry = None
    db.commit()
    logger.info("google_disconnected", user_hash=user_hash(user.id), revoked=revoked)
    return revoked


def _user_fk_columns(table):
    return [c for c in table.columns if any(fk.column.table.name == "users" for fk in c.foreign_keys)]


def _delete_agent_rows(db: Session, uid, deleted: dict) -> None:
    """togi-agent's tables live in this DB but not in Base.metadata (its own alembic), and
    agent_chat_sessions.userId has no FK. No-op where the agent was never migrated."""
    if not db.execute(text("SELECT to_regclass('public.agent_chat_sessions') IS NOT NULL")).scalar():
        return
    own = 'SELECT id FROM agent_chat_sessions WHERE "userId" = :uid'
    for table, sql in (
        ("agent_actions", f'DELETE FROM agent_actions WHERE "sessionId" IN ({own})'),
        ("agent_chat_messages", f'DELETE FROM agent_chat_messages WHERE "sessionId" IN ({own})'),
        ("agent_chat_sessions", 'DELETE FROM agent_chat_sessions WHERE "userId" = :uid'),
    ):
        n = db.execute(text(sql), {"uid": uid}).rowcount
        if n:
            deleted[table] = n


def delete_attachment_files(storage_keys) -> None:
    """Remove attachment files. Call only after the deleting transaction committed."""
    from app.services.feedback_uploads import path_for
    for key in storage_keys:
        try:
            path_for(key).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("attachment_file_delete_failed", error=type(exc).__name__)


def delete_user_data(db: Session, user: User) -> Tuple[dict, list]:
    """Delete `user` and every row they own in the caller's transaction (not committed here).
    Returns ({table: rows deleted} for non-empty tables, attachment storage keys). The caller
    commits, then passes the keys to delete_attachment_files, so a failed commit keeps files."""
    uid, email = user.id, (user.email or "").lower()
    tables = [t for t in Base.metadata.sorted_tables if t.name != "users"]
    scoped = {t.name: t for t in tables if "userId" in t.c}
    deleted: dict = {}

    # Files of attachments that are about to disappear (own tickets + anything they uploaded).
    att = FeedbackAttachment.__table__
    fb = scoped["suggestion_feedback"]
    own_tickets = select(fb.c.id).where(fb.c.userId == uid)
    storage_keys = [r[0] for r in db.execute(
        select(att.c.storageKey).where((att.c.feedbackId.in_(own_tickets)) | (att.c.uploadedBy == uid))
    )]

    # Pointers from other users' rows: keep their row, drop the link and the actor email.
    for t in scoped.values():
        for c in _user_fk_columns(t):
            if c.name != "userId":
                db.execute(update(t).where(c == uid).values({c.name: None}))
    ev = FeedbackEvent.__table__
    db.execute(update(ev).where(ev.c.actor == email).values(actor=None))

    for t in reversed(tables):  # dependency order reversed: children before parents
        conds = []
        if "userId" in t.c:
            conds.append(t.c.userId == uid)
        else:
            conds += [c == uid for c in _user_fk_columns(t)]  # authored comments / uploads
            # access_log (actorUserId/subjectUserId, no FK) is kept on purpose: the internal
            # access trail must survive account deletion, and it holds only ids and timestamps.
            for c in t.columns:
                for fk in c.foreign_keys:
                    parent = fk.column.table
                    if fk.ondelete == "CASCADE" and parent.name in scoped:
                        conds.append(c.in_(select(parent.c.id).where(parent.c.userId == uid)))
        for cond in conds:
            n = db.execute(delete(t).where(cond)).rowcount
            if n:
                deleted[t.name] = deleted.get(t.name, 0) + n
    _delete_agent_rows(db, uid, deleted)
    db.execute(delete(User.__table__).where(User.__table__.c.id == uid))
    db.flush()
    return deleted, storage_keys


def _row(model, obj, exclude=()) -> dict:
    return jsonable_encoder({c.name: getattr(obj, c.name) for c in model.__table__.columns if c.name not in exclude})


def iter_export(session_factory: Callable[[], Session], user_id) -> Iterator[str]:
    """The user's account data (`_EXPORT_SECTIONS`) as one JSON document, yielded in chunks with rows read in batches, so
    a large account never sits in memory. Owns its session: FastAPI closes the request's
    session before a streamed body is read."""
    db = session_factory()
    try:
        user = db.query(User).filter(User.id == user_id).one()
        profile = _row(User, user, exclude=_PROFILE_SECRET_COLUMNS)
        profile["hasGoogleConnected"] = user.googleAccessToken is not None
        yield '{"exportVersion":1,"notIncluded":' + json.dumps(EXPORT_NOT_INCLUDED) + ',"profile":' + json.dumps(profile)
        for name, model in _EXPORT_SECTIONS:
            yield f',"{name}":['
            q = db.query(model).filter(model.userId == user_id).order_by(model.id).yield_per(EXPORT_BATCH)
            first = True
            for obj in q:
                yield ("" if first else ",") + json.dumps(_row(model, obj))
                first = False
            yield "]"
        yield "}"
    finally:
        db.close()


def check_reauth(user: User, password: Optional[str], confirm: Optional[str], session_created_at) -> Optional[str]:
    """None if the caller proved it is really them, else the reason (HTTP 403 detail).
    Password accounts: the current password. Google-only: the typed phrase plus a session
    started within RECENT_LOGIN_MINUTES (a stolen idle session cannot erase the account)."""
    from app.auth import verify_password
    if user.passwordHash:
        if not password or not verify_password(password, user.passwordHash):
            return "Incorrect password"
        return None
    if (confirm or "").strip() != CONFIRM_PHRASE:
        return f"Type {CONFIRM_PHRASE} to confirm"
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.RECENT_LOGIN_MINUTES)
    if session_created_at is None or session_created_at < cutoff:
        return "Sign in again, then retry (recent sign-in required)"
    return None
