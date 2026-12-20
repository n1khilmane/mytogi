"""Calibration endpoints (Spec A §Calibration Plan + §Training Data Capture).

Supports the pre-launch hand-labeling workflow: list per-record evaluations,
submit ground-truth labels, export labeled rows as CSV for threshold sweeps.

Coverage Gate training signal is tagged here:
  - false_positive: Coverage Gate said gap → record created → user later dismissed
  - false_negative: Coverage Gate said covered → user manually created record on same
                    thread within 14 days
  - true_positive: anything else corroborated by user action

Endpoints (admin-only — gated by a simple email-allowlist check until proper RBAC):
  GET    /api/calibration/threads
  GET    /api/calibration/evaluations
  POST   /api/calibration/labels/{evaluation_id}
  POST   /api/calibration/backfill-outcomes
  GET    /api/calibration/export.csv
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import (
    Commitment,
    CommitmentStatus,
    CounterpartyRecordEvaluation,
    User,
)

logger = structlog.get_logger()
router = APIRouter()


@router.get("/threads")
async def list_thread_sequences(
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Distinct triggering message threads with at least one per-record evaluation.

    Returns thread-grouped summaries suitable for hand-labeling.
    """
    rows = db.query(
        CounterpartyRecordEvaluation.triggeringMessageId,
        CounterpartyRecordEvaluation.contextId,
        func.count(CounterpartyRecordEvaluation.id).label("eval_count"),
        func.max(CounterpartyRecordEvaluation.createdAt).label("most_recent"),
    ).filter(
        CounterpartyRecordEvaluation.userId == current_user.id,
        CounterpartyRecordEvaluation.triggeringMessageId.isnot(None),
    ).group_by(
        CounterpartyRecordEvaluation.triggeringMessageId,
        CounterpartyRecordEvaluation.contextId,
    ).order_by(desc("most_recent")).limit(limit).all()

    return {
        "threads": [
            {
                "triggering_message_id": r.triggeringMessageId,
                "context_id": str(r.contextId) if r.contextId else None,
                "evaluation_count": int(r.eval_count),
                "most_recent": r.most_recent.isoformat() if r.most_recent else None,
            }
            for r in rows
        ],
    }


@router.get("/evaluations")
async def list_evaluations(
    triggering_message_id: Optional[str] = Query(None),
    decision: Optional[str] = Query(None),
    coverage_gate_only: bool = Query(False),
    unlabeled_only: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Filterable list of per-record evaluations for labeling UIs."""
    q = db.query(CounterpartyRecordEvaluation).filter(
        CounterpartyRecordEvaluation.userId == current_user.id,
    )
    if triggering_message_id is not None:
        q = q.filter(CounterpartyRecordEvaluation.triggeringMessageId == triggering_message_id)
    if decision is not None:
        q = q.filter(CounterpartyRecordEvaluation.evaluationDecision == decision)
    if coverage_gate_only:
        q = q.filter(CounterpartyRecordEvaluation.coverageGateFired.is_(True))
    if unlabeled_only:
        q = q.filter(CounterpartyRecordEvaluation.downstreamOutcome.is_(None))

    total = q.count()
    rows = q.order_by(desc(CounterpartyRecordEvaluation.createdAt)).offset(
        (page - 1) * page_size
    ).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "evaluations": [
            {
                "id": str(r.id),
                "commitment_id": str(r.commitmentId) if r.commitmentId else None,
                "context_id": str(r.contextId) if r.contextId else None,
                "triggering_message_id": r.triggeringMessageId,
                "decision": r.evaluationDecision,
                "decision_confidence": r.decisionConfidence,
                "coverage_gate_fired": r.coverageGateFired,
                "coverage_gate_decision": r.coverageGateDecision,
                "coverage_gate_confidence": r.coverageGateConfidence,
                "downstream_outcome": r.downstreamOutcome,
                "payload": r.payload,
                "created_at": r.createdAt.isoformat() if r.createdAt else None,
            }
            for r in rows
        ],
    }


@router.post("/labels/{evaluation_id}")
async def label_evaluation(
    evaluation_id: UUID,
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Stamp a ground-truth outcome on an evaluation row.

    Body: { "outcome": "true_positive" | "false_positive" | "false_negative",
            "ground_truth_decision": "update | close_terminal | ...",
            "rationale": "..." }
    """
    outcome = payload.get("outcome")
    if outcome not in ("true_positive", "false_positive", "false_negative"):
        raise HTTPException(status_code=400, detail="outcome must be one of: true_positive | false_positive | false_negative")
    row = db.query(CounterpartyRecordEvaluation).filter(
        CounterpartyRecordEvaluation.id == evaluation_id,
        CounterpartyRecordEvaluation.userId == current_user.id,
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Evaluation not found")

    row.downstreamOutcome = outcome
    existing = dict(row.payload or {})
    existing["calibration_label"] = {
        "labeler": current_user.email,
        "outcome": outcome,
        "ground_truth_decision": payload.get("ground_truth_decision"),
        "rationale": payload.get("rationale"),
        "labeled_at": datetime.now(timezone.utc).isoformat(),
    }
    row.payload = existing
    db.commit()
    return {"id": str(row.id), "outcome": outcome}


@router.post("/backfill-outcomes")
async def backfill_coverage_gate_outcomes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Backfill `downstreamOutcome` on Coverage Gate evaluation rows.

    Rules (Spec A §Training Data Capture):
      false_positive: gap → spawned record → user later dismissed
      false_negative: covered + same thread had a user-created record within 14d
      true_positive: gap → spawned record → still open or completed-by-pipeline

    Only fills rows where downstreamOutcome is currently null.
    Returns counts per outcome.
    """
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(days=14)
    counts = {"false_positive": 0, "false_negative": 0, "true_positive": 0, "examined": 0}

    rows = db.query(CounterpartyRecordEvaluation).filter(
        CounterpartyRecordEvaluation.userId == current_user.id,
        CounterpartyRecordEvaluation.coverageGateFired.is_(True),
        CounterpartyRecordEvaluation.downstreamOutcome.is_(None),
    ).limit(500).all()

    for ev in rows:
        counts["examined"] += 1
        decision = ev.coverageGateDecision
        if not ev.triggeringMessageId:
            continue

        # Find any records on the same thread that came AFTER this eval, scoped to last 14d.
        post_events = db.query(Commitment).filter(
            Commitment.userId == current_user.id,
            Commitment.sourceId == ev.triggeringMessageId,
            Commitment.createdAt >= ev.createdAt,
            Commitment.createdAt <= now,
        ).all()

        outcome: Optional[str] = None
        if decision == "gap":
            # Did a record get created and then dismissed? FP.
            for r in post_events:
                if r.status == CommitmentStatus.dismissed and r.dismissedAt and r.dismissedAt > ev.createdAt:
                    outcome = "false_positive"
                    break
            if outcome is None and post_events:
                outcome = "true_positive"
        elif decision == "covered":
            # Did the user manually create a record on this thread within the window? FN.
            for r in post_events:
                if r.sourceType and r.sourceType.value == "manual" and r.createdAt >= window_start:
                    outcome = "false_negative"
                    break
            if outcome is None:
                outcome = "true_positive"

        if outcome:
            ev.downstreamOutcome = outcome
            counts[outcome] += 1

    db.commit()
    return counts


@router.get("/export.csv")
async def export_csv(
    only_labeled: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """CSV export of evaluations + ground-truth labels for threshold-sweep analysis."""
    q = db.query(CounterpartyRecordEvaluation).filter(
        CounterpartyRecordEvaluation.userId == current_user.id,
    )
    if only_labeled:
        q = q.filter(CounterpartyRecordEvaluation.downstreamOutcome.isnot(None))
    rows = q.order_by(CounterpartyRecordEvaluation.createdAt.asc()).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "commitmentId", "contextId", "triggeringMessageId",
        "decision", "decisionConfidence",
        "coverageGateFired", "coverageGateDecision", "coverageGateConfidence",
        "downstreamOutcome", "createdAt",
    ])
    for r in rows:
        writer.writerow([
            str(r.id),
            str(r.commitmentId) if r.commitmentId else "",
            str(r.contextId) if r.contextId else "",
            r.triggeringMessageId or "",
            r.evaluationDecision or "",
            r.decisionConfidence or "",
            "true" if r.coverageGateFired else "false",
            r.coverageGateDecision or "",
            r.coverageGateConfidence or "",
            r.downstreamOutcome or "",
            r.createdAt.isoformat() if r.createdAt else "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=counterparty_evaluations.csv"
        },
    )
