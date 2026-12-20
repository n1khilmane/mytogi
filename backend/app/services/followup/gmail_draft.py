"""Native Gmail draft creation for follow-ups (Spec 5 — Send = native draft + mark-sent).

Builds an RFC-822 reply and creates it as a Gmail draft via the `gmail.compose` scope
(`drafts().create`). The user opens it in Gmail and sends; we detect the outbound
("mark sent"). No autonomous send. Threading: set the message `threadId` + reply headers
(In-Reply-To / References) + a matching "Re:" subject so Gmail attaches the draft.
"""
from __future__ import annotations

import base64
from email.mime.text import MIMEText
from email.utils import parseaddr
from typing import List, Optional, Tuple

import structlog
from sqlalchemy.orm import Session

from app.models import FollowupDraft, User

logger = structlog.get_logger()


def build_mime_message(
    *, to_email: str, from_email: Optional[str], subject: str, body: str,
    in_reply_to: Optional[str] = None, references: Optional[str] = None,
    cc: Optional[List[str]] = None,
) -> str:
    """Return a base64url-encoded RFC-822 message (Gmail `raw` format)."""
    msg = MIMEText(body or "", "plain", "utf-8")
    msg["To"] = to_email or ""
    if cc:
        msg["Cc"] = ", ".join(cc)
    if from_email:
        msg["From"] = from_email
    msg["Subject"] = subject
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def resolve_reply_headers(
    service, thread_id: str, user_email: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """From the thread, derive (recipient email, subject, In-Reply-To, References) by
    reading the latest counterparty (non-user) message headers. Best-effort."""
    try:
        thread = service.users().threads().get(
            userId="me", id=thread_id, format="metadata",
            metadataHeaders=["From", "Subject", "Message-ID", "References"],
        ).execute()
    except Exception as e:  # noqa: BLE001
        logger.warning("followup_reply_headers_failed", thread_id=thread_id, error=str(e))
        return None, None, None, None

    to_email = subject = msg_id = refs = None
    for m in thread.get("messages", []):
        headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        frm = headers.get("from", "")
        if user_email and user_email.lower() in frm.lower():
            continue  # skip the user's own messages — we reply to the counterparty
        addr = parseaddr(frm)[1]
        if addr:
            to_email = addr
        subject = headers.get("subject") or subject
        msg_id = headers.get("message-id") or msg_id
        refs = headers.get("references") or refs

    in_reply_to = msg_id
    references = (f"{refs} {msg_id}".strip() if (refs and msg_id) else (msg_id or refs))
    return to_email, subject, in_reply_to, references


def reply_subject(subject: str, *, in_thread: bool) -> str:
    """"Re:" only when the draft replies in an existing thread. A fresh email (UI v4 Send
    for an ask with no source thread) keeps the subject as written."""
    if in_thread and not subject.lower().startswith("re:"):
        return f"Re: {subject}"
    return subject


def _dedupe_cc(cc: Optional[List[str]], *, to_email: Optional[str], user: User, db: Session) -> Optional[List[str]]:
    """Cc minus the resolved To (a threaded reply goes to the last non-user sender, who may be
    one of the extra holders), the user and the user's aliases; case-insensitive, order kept."""
    if not cc:
        return None
    skip = {(to_email or "").lower(), (getattr(user, "email", None) or "").lower()}
    try:
        from app.auth import build_user_identity
        skip.update(a.lower() for a in (build_user_identity(user, db).get("email_aliases") or []))
    except Exception:  # noqa: BLE001 — aliases are best-effort
        pass
    out: List[str] = []
    for a in cc:
        k = (a or "").strip().lower()
        if k and "@" in k and k not in skip:
            skip.add(k)
            out.append(a.strip())
    return out or None


def _best_recipient(draft: FollowupDraft) -> str:
    cp = draft.counterpartyEmailOrDomain or ""
    return cp if "@" in cp else ""   # a bare domain isn't a sendable address; user fills it in Gmail


async def create_followup_gmail_draft(
    db: Session, *, user: User, draft: FollowupDraft, cc: Optional[List[str]] = None,
) -> Optional[str]:
    """Create the native Gmail draft for `draft` and return the Gmail draft id.
    `cc` = the other holders of a multi-person waiting-on item (UI v4)."""
    from app.services.gmail.gmail import get_gmail_service
    service = await get_gmail_service(user, db)

    to_email = subject = in_reply_to = references = None
    if draft.threadId:
        to_email, subject, in_reply_to, references = resolve_reply_headers(
            service, draft.threadId, getattr(user, "email", None),
        )
    to_email = to_email or _best_recipient(draft)
    subject = reply_subject(subject or draft.subject or "Following up", in_thread=bool(draft.threadId))
    cc = _dedupe_cc(cc, to_email=to_email, user=user, db=db)

    raw = build_mime_message(
        to_email=to_email, from_email=getattr(user, "email", None), subject=subject,
        body=draft.body or "", in_reply_to=in_reply_to, references=references, cc=cc,
    )
    message = {"raw": raw}
    if draft.threadId:
        message["threadId"] = draft.threadId

    created = service.users().drafts().create(userId="me", body={"message": message}).execute()
    return created.get("id")
