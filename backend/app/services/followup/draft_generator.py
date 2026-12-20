"""Follow-up draft generation orchestrator (Spec 5).

Given a `FollowupCandidate` (a bundled counterparty+context group needing a draft):
re-read status (pre-draft status read), fetch thread history, lazily infer role, call Kit,
and persist a `FollowupDraft` (status=ready) + a `follow_up_draft_generated` event.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from app.models import (
    Account,
    CommitmentEventLog,
    CommitmentEventType,
    FollowupDraft,
    FollowupDraftStatus,
    User,
)
from app.services.detection.inferred_dates import business_days_between, utc_now
from app.services.detection.role_inference import ensure_role
from app.services.followup.kit_followup import FollowupBriefing, generate_followup_draft
from app.services.followup.trigger import FollowupCandidate
from app.services.intelligence.dependency_status import is_current

logger = structlog.get_logger()


def _prior_label(n: int) -> str:
    return {0: "none", 1: "first", 2: "second"}.get(n) or "third+"


def _elapsed_desc(created: Optional[datetime], now: datetime) -> str:
    if created is None:
        return "unknown"
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return f"{business_days_between(created, now)} business days since detected"


def format_thread_excerpt(thread: dict, floor: int) -> str:
    """Render the last `floor` thread messages oldest→newest for the briefing. The user's own
    messages are labelled "[You]" — the prompt's "You are writing as <name>" line carries the name."""
    msgs = (thread or {}).get("messages") or []
    take = msgs[-floor:] if len(msgs) > floor else msgs
    lines = []
    for m in take:
        frm = m.get("from") or {}
        who = "You" if m.get("isFromUser") else (frm.get("name") or frm.get("email") or "Counterparty")
        body = (m.get("body") or "").strip()[:600]
        if body:
            lines.append(f"[{who}] {body}")
    return "\n\n".join(lines)


async def fetch_thread_excerpt(user: User, thread_id: Optional[str], db: Session, floor: int) -> str:
    if not thread_id:
        return ""
    try:
        from app.services.gmail.gmail import get_thread_for_user
        thread = await get_thread_for_user(user, thread_id, db)
        return format_thread_excerpt(thread, floor)
    except Exception as e:  # noqa: BLE001
        logger.warning("followup_thread_fetch_failed", thread_id=thread_id, error=str(e))
        return ""


def _user_display_name(user: User) -> Optional[str]:
    """The name the drafts are written as — what `build_user_identity` would report, without
    the org-chart query."""
    return (getattr(user, "displayName", None) or getattr(user, "name", None) or "").strip() or None


def generate_draft_for_candidate(
    db: Session, *, user: User, candidate: FollowupCandidate, thread_excerpt: str,
) -> Optional[FollowupDraft]:
    """Generate + persist a draft for a candidate group. Returns the draft, or None if the
    lead dependency is no longer current (pre-draft status read). Caller commits."""
    now = utc_now()
    lead = candidate.deps[0]

    # Pre-Draft Status Read — re-confirm the lead is still open (closed → suppress).
    db.refresh(lead)
    if not is_current(lead):
        logger.info("followup_predraft_status_skip", commitment_id=str(lead.id), status=lead.status.value)
        return None

    role, _conf = ensure_role(
        db, user_id=user.id, counterparty_email=candidate.counterparty,
        display_name=lead.counterpartyName, thread_excerpt=thread_excerpt,
    )

    account_type = None
    if candidate.context.accountId:
        acc = db.query(Account).filter(
            Account.id == candidate.context.accountId, Account.userId == candidate.context.userId,
        ).first()
        account_type = acc.accountType.value if (acc and acc.accountType) else None

    briefing = FollowupBriefing(
        expected_actions=[(d.description or d.title or "").strip() for d in candidate.deps if (d.description or d.title)],
        counterparty_name=lead.counterpartyName or candidate.counterparty or "there",
        counterparty_kind=lead.counterpartyKind.value if lead.counterpartyKind else None,
        role=role,
        account_type=account_type,
        context_label=candidate.context.name or "this deal",
        context_type=candidate.context.type.value if candidate.context.type else None,
        context_stage=candidate.context.stage,
        tone_level=candidate.tone_level,
        prior_follow_up_label=_prior_label(candidate.tone_level),
        elapsed_desc=_elapsed_desc(lead.createdAt, now),
        thread_excerpt=thread_excerpt,
        other_deps=[(d.description or d.title or "").strip() for d in candidate.deps[1:]],
        surface_only=candidate.surface_only,
        user_name=_user_display_name(user),
    )
    result = generate_followup_draft(briefing)

    draft = FollowupDraft(
        userId=user.id,
        contextId=candidate.context.id,
        counterpartyEmailOrDomain=candidate.counterparty,
        threadId=candidate.thread_id,
        leadCommitmentId=lead.id,
        dependencyIds=[str(d.id) for d in candidate.deps],
        status=FollowupDraftStatus.ready,
        toneLevel=result.tone_level,
        subject=result.subject,
        body=result.body,
    )
    db.add(draft)
    db.flush()
    db.add(CommitmentEventLog(
        commitmentId=lead.id,
        contextId=candidate.context.id,
        userId=user.id,
        eventType=CommitmentEventType.follow_up_draft_generated,
        actor="system",
        payload={
            "draft_id": str(draft.id),
            "tone_level": result.tone_level,
            "strategic": result.strategic,
            "dependencies": [str(d.id) for d in candidate.deps],
            "source": result.source,
            "low_confidence": candidate.any_low_confidence,
            "surface_only": candidate.surface_only,
        },
    ))
    return draft
