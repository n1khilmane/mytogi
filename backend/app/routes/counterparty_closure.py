"""Counterparty Commitment Completion Detection — closure API (Spec 4).

Surfaces and actions for closing a counterparty dependency because it was fulfilled.
Channel 2 (inbound signal match) runs in the background on inbound; these endpoints
expose the resulting suggestions + the Channel 1 user actions, for both the Gmail
overlay and the Pending Blockers dashboard.

  GET  /api/counterparty-closure/pending                 — suggestions + recently-closed
  POST /api/counterparty-closure/{id}/confirm            — confirm a low-conf suggestion → close
  POST /api/counterparty-closure/{id}/dismiss-suggestion — dismiss a low-conf suggestion → current
  POST /api/counterparty-closure/{id}/reopen             — undo/reject a completed close (window)
  POST /api/counterparty-closure/{id}/dismiss            — Channel 1 dismiss (current dependency)
  GET  /api/counterparty-closure/{id}/ball-transfer/suggestion — Kit pre-fill
  POST /api/counterparty-closure/{id}/ball-transfer      — Channel 1 ball-transfer (+ user commitment)
  POST /api/counterparty-closure/{id}/date-override      — override a counterparty-suggested date
  POST /api/counterparty-closure/context/{id}/complete   — Channel 1 context completed (cascade)
  POST /api/counterparty-closure/context/{id}/undo       — single cascade undo
"""
from __future__ import annotations

from typing import Any, Dict, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.feedback_helpers import derive_failure_stage, snapshot_commitment
from app.models import (
    ClosureChannel,
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    DateSource,
    FeedbackType,
    OutputClass,
    SuggestionFeedback,
    User,
)
from app.services.detection import counterparty_closure_service as closure
from app.services.detection import kit_service
from app.services.detection.completion_service import is_within_undo_window, undo_until
from app.utils import normalize_gmail_id

logger = structlog.get_logger()
router = APIRouter()


# ----- request bodies -----
class ReopenRequest(BaseModel):
    mode: str = "undo"            # "undo" | "reject"
    reason: Optional[str] = None
    free_text: Optional[str] = None


class BallTransferRequest(BaseModel):
    new_commitment_text: Optional[str] = None


class DateOverrideRequest(BaseModel):
    new_date: str                # ISO date string


class ContextUndoRequest(BaseModel):
    cascade_id: Optional[str] = None


class DismissSuggestionRequest(BaseModel):
    reason_category: Optional[str] = None
    reason_text: Optional[str] = None


# ----- helpers -----
def _load_record(db: Session, record_id: UUID, user: User) -> Commitment:
    rec = db.query(Commitment).filter(
        Commitment.id == record_id,
        Commitment.userId == user.id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
    ).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Dependency not found")
    return rec


def _record_closure_feedback(
    db: Session,
    record: Commitment,
    feedback_type: FeedbackType,
    reason_category: Optional[str] = None,
    reason_text: Optional[str] = None,
) -> None:
    """Capture a closure-lifecycle correction for calibration/training (Feedback
    Signal Standards), mirroring counterparty_dashboard.py. pipeline='closure_v1'
    so the WOO/closure flow is reviewable in the Feedback dashboard alongside the
    user-commitment ('commitment_v1') and counterparty ('counterparty_v1') flows."""
    db.add(SuggestionFeedback(
        userId=record.userId,
        feedbackType=feedback_type,
        commitmentId=record.id,
        pipeline="closure_v1",
        reasonCategory=reason_category,
        reasonText=reason_text,
        originalSuggestion=snapshot_commitment(record),
        commitmentType=record.type,
        flags=record.flags,
        failureStage=(
            derive_failure_stage(reason_category)
            if feedback_type in (FeedbackType.dismiss, FeedbackType.reopen) and reason_category
            else None
        ),
    ))


def _latest_evidence(db: Session, record_id: UUID) -> Optional[str]:
    """Pull fulfilling_evidence from the most recent closure event for the card."""
    ev = db.query(CommitmentEventLog).filter(
        CommitmentEventLog.commitmentId == record_id,
        CommitmentEventLog.eventType.in_([
            CommitmentEventType.closure_suggested_low_confidence,
            CommitmentEventType.dependency_closed,
        ]),
    ).order_by(desc(CommitmentEventLog.createdAt)).first()
    if ev and isinstance(ev.payload, dict):
        return ev.payload.get("fulfilling_evidence")
    return None


def _serialize_closure(db: Session, c: Commitment) -> Dict[str, Any]:
    undo_at = undo_until(c.completedAt) if c.completedAt else None
    return {
        "id": str(c.id),
        "title": c.title or (c.description[:80] if c.description else ""),
        "description": c.description,
        "actor_name": c.counterpartyName,
        "actor_email_or_domain": c.counterpartyEmailOrDomain,
        "status": c.status.value,
        "closure_engagement_state": c.closureEngagementState,
        "closure_reason": c.closureReason,
        "closure_confidence": c.closureConfidence,
        "fulfilling_evidence": _latest_evidence(db, c.id),
        "closure_detection_at": c.closureDetectionAt.isoformat() if c.closureDetectionAt else None,
        "completed_at": c.completedAt.isoformat() if c.completedAt else None,
        "undo_until": undo_at.isoformat() if undo_at else None,
        "context_id": str(c.primaryContextId) if c.primaryContextId else None,
        "source_thread_id": c.sourceThreadId,
    }


def pending_closures_payload(
    db: Session,
    current_user: User,
    thread_id: Optional[str] = None,
    context_id: Optional[UUID] = None,
) -> Dict[str, Any]:
    """Low-confidence closure suggestions + recently-closed (within the Undo Window).

    Shared by GET /pending below and GET /api/gmail/thread-context (rollout 05 P3).
    """
    base = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
    )
    if thread_id:
        # Normalize the InboxSDK contextual id (decimal/prefixed) to the stored hex
        # form — same as contextual-commitments — else the decimal id never matches.
        base = base.filter(Commitment.sourceThreadId == normalize_gmail_id(thread_id))
    if context_id:
        base = base.filter(Commitment.primaryContextId == context_id)

    suggestions = base.filter(
        Commitment.status == CommitmentStatus.closure_pending_review,
    ).order_by(desc(Commitment.closureDetectionAt)).all()

    closed = base.filter(
        Commitment.status == CommitmentStatus.completed,
        Commitment.closureChannel == ClosureChannel.inbound_signal_match.value,
        Commitment.completedAt.isnot(None),
    ).order_by(desc(Commitment.completedAt)).all()
    recently_closed = [c for c in closed if is_within_undo_window(c)]

    return {
        "suggestions": [_serialize_closure(db, c) for c in suggestions],
        "recently_closed": [_serialize_closure(db, c) for c in recently_closed],
    }


# ----- endpoints -----
@router.get("/pending")
async def get_pending(
    thread_id: Optional[str] = Query(None),
    context_id: Optional[UUID] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Route wrapper — logic lives in pending_closures_payload."""
    return pending_closures_payload(db, current_user, thread_id, context_id)


@router.post("/{record_id}/confirm")
async def confirm_closure(
    record_id: UUID,
    surface: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rec = _load_record(db, record_id, current_user)
    try:
        status, undo_at = closure.confirm_counterparty_closure(
            db, record=rec, actor=current_user.email, surface=surface,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _record_closure_feedback(db, rec, FeedbackType.confirm, reason_category="closure_confirmed")
    db.commit()
    return {"id": str(rec.id), "status": status.value, "undo_until": undo_at.isoformat()}


@router.post("/{record_id}/dismiss-suggestion")
async def dismiss_suggestion(
    record_id: UUID,
    body: Optional[DismissSuggestionRequest] = None,
    surface: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rec = _load_record(db, record_id, current_user)
    try:
        restored = closure.dismiss_counterparty_suggestion(
            db, record=rec, actor=current_user.email, surface=surface,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _record_closure_feedback(
        db, rec, FeedbackType.dismiss,
        reason_category=(body.reason_category if body and body.reason_category else "closure_suggestion_dismissed"),
        reason_text=(body.reason_text if body else None),
    )
    db.commit()
    return {"id": str(rec.id), "status": restored.value}


@router.post("/{record_id}/reopen")
async def reopen_closure(
    record_id: UUID,
    body: ReopenRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rec = _load_record(db, record_id, current_user)
    try:
        restored = closure.reopen_counterparty_closure(
            db, record=rec, actor=current_user.email,
            mode=body.mode, reason=body.reason, free_text=body.free_text,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Reopen = the closure was wrong (esp. a high-confidence auto-close) — key signal.
    _record_closure_feedback(
        db, rec, FeedbackType.reopen,
        reason_category=body.reason or "closure_reopened", reason_text=body.free_text,
    )
    db.commit()
    return {"id": str(rec.id), "status": restored.value}


@router.post("/{record_id}/dismiss")
async def dismiss_dependency(
    record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rec = _load_record(db, record_id, current_user)
    status = closure.dismiss_dependency(db, record=rec, actor=current_user.email)
    _record_closure_feedback(db, rec, FeedbackType.dismiss, reason_category="dependency_dismissed")
    db.commit()
    return {"id": str(rec.id), "status": status.value}


@router.post("/{record_id}/ack-fulfilled")
async def ack_fulfilled_closure(
    record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """User dismissed the 'Counterparty commitment fulfilled' notice without reopening —
    they accept the auto-close as correct. Records a confirm-flavoured feedback row so the
    acknowledgement is legible in the Feedback dashboard. Does NOT change the record status."""
    rec = _load_record(db, record_id, current_user)
    if rec.status != CommitmentStatus.completed:
        raise HTTPException(status_code=400, detail="Record is not completed")
    _record_closure_feedback(db, rec, FeedbackType.confirm, reason_category="fulfilled_notice_dismissed")
    db.commit()
    return {"id": str(rec.id)}


@router.get("/{record_id}/ball-transfer/suggestion")
async def ball_transfer_suggestion(
    record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rec = _load_record(db, record_id, current_user)
    ctx = (
        db.query(Context).filter(Context.id == rec.primaryContextId, Context.userId == rec.userId).first()
        if rec.primaryContextId else None
    )
    suggestion = kit_service.suggest_ball_transfer_commitment(
        dependency_action=rec.description or rec.title or "",
        counterparty_name=rec.counterpartyName,
        context_name=ctx.name if ctx else None,
        context_type=ctx.type.value if (ctx and ctx.type) else None,
        thread_excerpt=rec.sourceText or "",
    )
    return {"id": str(rec.id), "suggestion": suggestion}


@router.post("/{record_id}/ball-transfer")
async def ball_transfer(
    record_id: UUID,
    body: BallTransferRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rec = _load_record(db, record_id, current_user)
    text = (body.new_commitment_text or "").strip()
    if not text:
        ctx = (
            db.query(Context).filter(Context.id == rec.primaryContextId, Context.userId == rec.userId).first()
            if rec.primaryContextId else None
        )
        text = kit_service.suggest_ball_transfer_commitment(
            dependency_action=rec.description or rec.title or "",
            counterparty_name=rec.counterpartyName,
            context_name=ctx.name if ctx else None,
            context_type=ctx.type.value if (ctx and ctx.type) else None,
            thread_excerpt=rec.sourceText or "",
        )
    new_c = closure.ball_transfer(
        db, record=rec, actor=current_user.email, new_commitment_text=text,
    )
    _record_closure_feedback(db, rec, FeedbackType.confirm, reason_category="ball_transfer")
    db.commit()
    return {
        "id": str(rec.id),
        "status": rec.status.value,
        "new_commitment": {"id": str(new_c.id), "description": new_c.description},
    }


@router.post("/{record_id}/date-override")
async def date_override(
    record_id: UUID,
    body: DateOverrideRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Override a counterparty-suggested date (date_update_suggested). Sets the record's
    due date to the user's value with date_source=explicit (user-authoritative)."""
    rec = _load_record(db, record_id, current_user)
    deadlines = dict(rec.deadlines or {})
    prior = deadlines.get("explicit_deadline")
    deadlines["explicit_deadline"] = body.new_date
    rec.deadlines = deadlines
    rec.dateSource = DateSource.explicit.value
    db.add(CommitmentEventLog(
        commitmentId=rec.id,
        contextId=rec.primaryContextId,
        userId=current_user.id,
        eventType=CommitmentEventType.counterparty_record_updated,
        actor=current_user.email,
        payload={
            "diff": {"due_date": {"before": prior, "after": body.new_date}},
            "meaningful": True,
            "reason": "user date override of counterparty-suggested date",
            "date_source": DateSource.explicit.value,
        },
    ))
    _record_closure_feedback(db, rec, FeedbackType.edit, reason_category="date_override")
    db.commit()
    return {"id": str(rec.id), "due_date": body.new_date, "date_source": rec.dateSource}


@router.post("/context/{context_id}/complete")
async def complete_context(
    context_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ctx = db.query(Context).filter(
        Context.id == context_id, Context.userId == current_user.id,
    ).first()
    if not ctx:
        raise HTTPException(status_code=404, detail="Context not found")
    summary = closure.complete_context(db, context=ctx, actor=current_user.email)
    db.commit()
    return summary


@router.post("/context/{context_id}/undo")
async def undo_context(
    context_id: UUID,
    body: ContextUndoRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ctx = db.query(Context).filter(
        Context.id == context_id, Context.userId == current_user.id,
    ).first()
    if not ctx:
        raise HTTPException(status_code=404, detail="Context not found")
    reopened = closure.undo_context_completion(
        db, context=ctx, actor=current_user.email, cascade_id=body.cascade_id,
    )
    db.commit()
    return {"context_id": str(ctx.id), "reopened": reopened, "active_state": ctx.activeState}
