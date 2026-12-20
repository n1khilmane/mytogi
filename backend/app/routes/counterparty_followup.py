"""Follow-up Execution API (Spec 5).

Surfaces follow-up drafts and their actions for the Pending Blockers dashboard and the
Gmail sidebar. Drafts are generated in the background (generate_followup_drafts beat);
these endpoints expose review / edit / compose-in-Gmail / mark-sent / reject + the
per-counterparty auto-draft preference and the staleness validation actions.

  GET  /api/counterparty-followup/pending-drafts          — ready + awaiting drafts
  GET  /api/counterparty-followup/drafts/{id}             — single draft
  POST /api/counterparty-followup/drafts/{id}/edit        — save inline edits
  POST /api/counterparty-followup/drafts/{id}/compose     — create native Gmail draft
  POST /api/counterparty-followup/commitments/{id}/compose — UI v4: user-written text → Gmail draft
  POST /api/counterparty-followup/drafts/{id}/mark-sent   — explicit mark-sent seal
  POST /api/counterparty-followup/drafts/{id}/reject      — reject (5 reasons)
  POST /api/counterparty-followup/drafts/{id}/regenerate  — supersede + regenerate
  POST /api/counterparty-followup/deps/{id}/staleness/{action}  — confirm|edit|dismiss
  GET|PUT /api/counterparty-followup/preferences/{counterparty} — auto-draft preference
"""
from __future__ import annotations

from typing import Any, Dict, Literal, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import (
    Commitment,
    CommitmentStatus,
    Context,
    CounterpartyFollowupPreference,
    FollowupAutoDraft,
    FollowupDraft,
    FollowupDraftStatus,
    OutputClass,
    User,
)
from app.services.detection.inferred_dates import utc_now
from app.services.followup import followup_service as fs
from app.services.followup.gmail_draft import create_followup_gmail_draft

logger = structlog.get_logger()
router = APIRouter()


# ----- request bodies -----
class EditDraftRequest(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None


class RejectRequest(BaseModel):
    reason: str
    snooze_hours: Optional[int] = None
    timing_or_draft: Optional[str] = None
    free_text: Optional[str] = None


class PreferenceRequest(BaseModel):
    auto_draft: str   # yes | no | surface_only


class ComposeForCommitmentRequest(BaseModel):
    body: str
    subject: Optional[str] = None
    # Seam for auto-send later; only "draft" is supported today (the user sends from Gmail).
    mode: Literal["draft", "send"] = "draft"


class GenerateRequest(BaseModel):
    context_id: UUID


# ----- helpers -----
def _load_draft(db: Session, draft_id: UUID, user: User) -> FollowupDraft:
    d = db.query(FollowupDraft).filter(
        FollowupDraft.id == draft_id, FollowupDraft.userId == user.id,
    ).first()
    if not d:
        raise HTTPException(status_code=404, detail="Draft not found")
    return d


def _serialize(db: Session, d: FollowupDraft) -> Dict[str, Any]:
    lead = None
    if d.leadCommitmentId:
        lead = db.query(Commitment).filter(
            Commitment.id == d.leadCommitmentId, Commitment.userId == d.userId,
        ).first()
    next_nudge = None
    if lead and lead.nextFollowUpAt:
        next_nudge = lead.nextFollowUpAt.isoformat()
    return {
        "id": str(d.id),
        "status": d.status.value if d.status else None,
        "tone_level": d.toneLevel,
        "subject": d.subject,
        "body": d.body,
        "edited": d.edited,
        "counterparty": d.counterpartyEmailOrDomain,
        "actor_name": lead.counterpartyName if lead else None,
        "context_id": str(d.contextId) if d.contextId else None,
        "thread_id": d.threadId,
        "dependency_ids": d.dependencyIds or [],
        "lead_summary": (lead.description or lead.title) if lead else None,
        "gmail_draft_id": d.gmailDraftId,
        "mark_sent_deadline": d.markSentDeadline.isoformat() if d.markSentDeadline else None,
        "next_follow_up_at": next_nudge,
        "prior_follow_up_count": lead.priorFollowUpCount if lead else None,
        "generated_at": d.generatedAt.isoformat() if d.generatedAt else None,
        "sent_at": d.sentAt.isoformat() if d.sentAt else None,
    }


def pending_drafts_payload(
    db: Session,
    current_user: User,
    thread_id: Optional[str] = None,
    context_id: Optional[UUID] = None,
) -> Dict[str, Any]:
    """Active follow-up drafts (ready + awaiting_mark_sent) for the dashboard / sidebar.

    Shared by GET /pending-drafts below and GET /api/gmail/thread-context (rollout 05 P3).
    """
    q = fs.active_drafts_query(db, current_user.id)  # lead still current — never a closed item
    if thread_id:
        q = q.filter(FollowupDraft.threadId == thread_id)
    if context_id:
        q = q.filter(FollowupDraft.contextId == context_id)
    drafts = q.order_by(desc(FollowupDraft.generatedAt)).all()
    return {"drafts": [_serialize(db, d) for d in drafts]}


# ----- endpoints -----
@router.get("/pending-drafts")
async def get_pending_drafts(
    thread_id: Optional[str] = Query(None),
    context_id: Optional[UUID] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Route wrapper — logic lives in pending_drafts_payload."""
    return pending_drafts_payload(db, current_user, thread_id, context_id)


@router.get("/drafts/{draft_id}")
async def get_draft(
    draft_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return _serialize(db, _load_draft(db, draft_id, current_user))


@router.post("/drafts/{draft_id}/edit")
async def edit_draft(
    draft_id: UUID,
    body: EditDraftRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    d = _load_draft(db, draft_id, current_user)
    if d.status not in (FollowupDraftStatus.ready, FollowupDraftStatus.generating):
        raise HTTPException(status_code=400, detail="Draft is not editable")
    diff = dict(d.editDiff or {})
    if body.subject is not None and body.subject != d.subject:
        diff["subject"] = {"before": d.subject, "after": body.subject}
        d.subject = body.subject
    if body.body is not None and body.body != d.body:
        diff["body"] = {"before": (d.body or "")[:200], "after": body.body[:200]}
        d.body = body.body
    if diff:
        d.edited = True
        d.editDiff = diff
    db.commit()
    return _serialize(db, d)


@router.post("/drafts/{draft_id}/compose")
async def compose_draft(
    draft_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Create the native Gmail draft from the (edited) content and enter awaiting_mark_sent."""
    d = _load_draft(db, draft_id, current_user)
    if d.status not in (FollowupDraftStatus.ready, FollowupDraftStatus.awaiting_mark_sent):
        raise HTTPException(status_code=400, detail="Draft is not composable")
    try:
        gmail_draft_id = await create_followup_gmail_draft(db, user=current_user, draft=d)
    except Exception as e:  # noqa: BLE001
        logger.warning("followup_compose_failed", draft_id=str(d.id), error=str(e))
        raise HTTPException(status_code=502, detail="Could not create the Gmail draft")
    fs.mark_awaiting_sent(db, draft=d, gmail_draft_id=gmail_draft_id)
    db.commit()
    return _serialize(db, d)


def _active_draft_for(db: Session, user: User, c: Commitment) -> Optional[FollowupDraft]:
    """The ready/awaiting follow-up draft that already covers this dependency, if any."""
    drafts = fs.active_drafts_query(db, user.id).order_by(desc(FollowupDraft.generatedAt)).all()
    cid = str(c.id)
    for d in drafts:
        if d.leadCommitmentId == c.id or cid in [str(x) for x in (d.dependencyIds or [])]:
            return d
    return None


def gmail_link(thread_id: Optional[str]) -> str:
    base = "https://mail.google.com/mail/u/0/"
    return f"{base}#all/{thread_id}" if thread_id else f"{base}#drafts"


@router.post("/commitments/{commitment_id}/compose")
async def compose_for_commitment(
    commitment_id: UUID,
    body: ComposeForCommitmentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """UI v4 Waiting on others "Send": turn the user's (edited) follow-up text into a native
    Gmail draft — in the source thread when there is one, else addressed to the
    counterparty's email. Called only after the client-side 3-2-1 countdown, so nothing
    lands in Gmail before the user commits. Reuses the Togi-generated draft covering this
    dependency when one is active; otherwise records a new FollowupDraft."""
    text = (body.body or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Follow-up text is empty")
    if body.mode != "draft":
        raise HTTPException(status_code=400, detail="Sending directly is not supported yet; use mode=draft")
    c = db.query(Commitment).filter(
        Commitment.id == commitment_id, Commitment.userId == current_user.id,
    ).first()
    if not c:
        raise HTTPException(status_code=404, detail="Commitment not found")
    cp = c.counterpartyEmailOrDomain or ""
    if not c.sourceThreadId and "@" not in cp:
        raise HTTPException(
            status_code=400,
            detail="No email thread or address for this person — add their email to send a follow-up",
        )

    d = _active_draft_for(db, current_user, c)
    if d is None:
        d = FollowupDraft(
            userId=current_user.id,
            contextId=c.primaryContextId,
            counterpartyEmailOrDomain=c.counterpartyEmailOrDomain,
            threadId=c.sourceThreadId,
            leadCommitmentId=c.id,
            dependencyIds=[str(c.id)],
            status=FollowupDraftStatus.ready,
            toneLevel=c.priorFollowUpCount or 0,
            subject=body.subject or c.title or "Following up",
            body=text,
            edited=True,
        )
        db.add(d)
        db.flush()
    else:
        if text != (d.body or ""):
            diff = dict(d.editDiff or {})
            diff["body"] = {"before": (d.body or "")[:200], "after": text[:200]}
            d.body, d.edited, d.editDiff = text, True, diff
        if body.subject:
            d.subject = body.subject

    # UI v4 multi-holder: the other people on the item ride along as Cc.
    skip = {(c.counterpartyEmailOrDomain or "").lower(), (getattr(current_user, "email", None) or "").lower()}
    cc = [h["email"] for h in (c.extraHolders or []) if h.get("email") and "@" in h["email"] and h["email"].lower() not in skip]
    try:
        gmail_draft_id = await create_followup_gmail_draft(db, user=current_user, draft=d, cc=cc or None)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.warning("followup_compose_for_commitment_failed", commitment_id=str(c.id), error=str(e))
        raise HTTPException(status_code=502, detail="Could not create the Gmail draft")
    fs.mark_awaiting_sent(db, draft=d, gmail_draft_id=gmail_draft_id)
    db.commit()
    return {**_serialize(db, d), "gmail_url": gmail_link(d.threadId)}


@router.post("/drafts/{draft_id}/mark-sent")
async def mark_sent(
    draft_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    d = _load_draft(db, draft_id, current_user)
    fs.seal_sent(db, draft=d, via="manual")
    db.commit()
    return _serialize(db, d)


@router.post("/drafts/{draft_id}/reject")
async def reject(
    draft_id: UUID,
    body: RejectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    d = _load_draft(db, draft_id, current_user)
    try:
        result = fs.reject_draft(
            db, draft=d, reason=body.reason, actor=current_user.email,
            snooze_hours=body.snooze_hours, timing_or_draft=body.timing_or_draft,
            free_text=body.free_text,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.commit()
    return result


@router.post("/drafts/{draft_id}/regenerate")
async def regenerate(
    draft_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Supersede the current draft and generate a fresh one over its still-open deps."""
    from app.services.followup.draft_generator import fetch_thread_excerpt, generate_draft_for_candidate
    from app.services.followup.trigger import FollowupCandidate
    from app.services.intelligence.dependency_status import is_current

    old = _load_draft(db, draft_id, current_user)
    ctx = db.query(Context).filter(Context.id == old.contextId, Context.userId == old.userId).first()
    deps = [d for d in fs.load_deps(db, old) if is_current(d)]
    if not ctx or not deps:
        raise HTTPException(status_code=400, detail="No open dependencies to regenerate")

    fs.supersede_draft(db, draft=old, reason="regeneration")
    candidate = FollowupCandidate(
        context=ctx, counterparty=old.counterpartyEmailOrDomain, deps=deps,
        tone_level=max((d.priorFollowUpCount or 0) for d in deps),
        thread_id=old.threadId, any_low_confidence=False, surface_only=False,
    )
    excerpt = await fetch_thread_excerpt(current_user, old.threadId, db, settings.FOLLOWUP_THREAD_FLOOR)
    new = generate_draft_for_candidate(db, user=current_user, candidate=candidate, thread_excerpt=excerpt)
    db.commit()
    if new is None:
        raise HTTPException(status_code=400, detail="Lead dependency is no longer open")
    return _serialize(db, new)


@router.post("/generate")
async def generate_for_context(
    body: GenerateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """On-demand "Compose follow-up" (Spec 3 §9) — generate a draft now for a context's
    highest-priority counterparty group, bypassing the overdue gate."""
    from app.services.followup.draft_generator import fetch_thread_excerpt, generate_draft_for_candidate
    from app.services.followup.trigger import FollowupCandidate, has_active_draft
    from app.services.intelligence.dependency_status import is_current

    ctx = db.query(Context).filter(
        Context.id == body.context_id, Context.userId == current_user.id,
    ).first()
    if not ctx:
        raise HTTPException(status_code=404, detail="Context not found")
    deps = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.primaryContextId == ctx.id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
    ).all()
    deps = [d for d in deps if is_current(d)]
    if not deps:
        raise HTTPException(status_code=400, detail="No open dependencies on this context")
    lead = deps[0]
    counterparty = lead.counterpartyEmailOrDomain
    group = [d for d in deps if d.counterpartyEmailOrDomain == counterparty]
    if has_active_draft(db, user_id=current_user.id, context_id=ctx.id, counterparty=counterparty):
        raise HTTPException(status_code=409, detail="An active draft already exists")

    candidate = FollowupCandidate(
        context=ctx, counterparty=counterparty, deps=group,
        tone_level=max((d.priorFollowUpCount or 0) for d in group),
        thread_id=lead.sourceThreadId, any_low_confidence=False, surface_only=False,
    )
    excerpt = await fetch_thread_excerpt(current_user, lead.sourceThreadId, db, settings.FOLLOWUP_THREAD_FLOOR)
    draft = generate_draft_for_candidate(db, user=current_user, candidate=candidate, thread_excerpt=excerpt)
    db.commit()
    if draft is None:
        raise HTTPException(status_code=400, detail="Lead dependency is no longer open")
    return _serialize(db, draft)


@router.post("/deps/{commitment_id}/staleness/{action}")
async def staleness_action(
    commitment_id: UUID,
    action: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Resolve a stale_pending_validation prompt: confirm (resume), edit (resume; edit via
    Spec 2), or dismiss (close the dependency)."""
    if action not in ("confirm", "edit", "dismiss"):
        raise HTTPException(status_code=400, detail="Invalid staleness action")
    dep = db.query(Commitment).filter(
        Commitment.id == commitment_id, Commitment.userId == current_user.id,
    ).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Dependency not found")
    if dep.status != CommitmentStatus.stale_pending_validation:
        raise HTTPException(status_code=400, detail="Dependency is not awaiting staleness validation")

    if action == "dismiss":
        from app.services.detection.counterparty_closure_service import dismiss_dependency
        dismiss_dependency(db, record=dep, actor=current_user.email)
    else:  # confirm | edit → resume normal flow
        dep.status = CommitmentStatus.pending if dep.acceptedAt else CommitmentStatus.detected
        dep.engagementResetAt = utc_now()
    db.commit()
    return {"id": str(dep.id), "status": dep.status.value, "action": action}


@router.get("/preferences/{counterparty}")
async def get_preference(
    counterparty: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    row = db.query(CounterpartyFollowupPreference).filter(
        CounterpartyFollowupPreference.userId == current_user.id,
        CounterpartyFollowupPreference.counterpartyEmailOrDomain == counterparty,
    ).first()
    return {"counterparty": counterparty, "auto_draft": row.autoDraft if row else FollowupAutoDraft.yes.value}


@router.put("/preferences/{counterparty}")
async def set_preference(
    counterparty: str,
    body: PreferenceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    try:
        value = FollowupAutoDraft(body.auto_draft)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid auto_draft value")
    row = db.query(CounterpartyFollowupPreference).filter(
        CounterpartyFollowupPreference.userId == current_user.id,
        CounterpartyFollowupPreference.counterpartyEmailOrDomain == counterparty,
    ).first()
    if row:
        row.autoDraft = value
    else:
        row = CounterpartyFollowupPreference(
            userId=current_user.id, counterpartyEmailOrDomain=counterparty, autoDraft=value,
        )
        db.add(row)
    db.commit()
    return {"counterparty": counterparty, "auto_draft": value.value}
