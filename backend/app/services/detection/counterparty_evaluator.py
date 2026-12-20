"""Counterparty per-record evaluator + Coverage Gate orchestrator (Spec A §Pipeline Structure).

Wraps the existing commitment_detector as a leaf. The detector still answers
"what commitments does this message contain?" — this orchestrator answers a
different question: "given a triggering message, how does it affect each open
counterparty record on this context, and is any new workstream uncovered?"

Pipeline steps (per spec):

  1. Per-record evaluation (BATCHED into one LLM call to control cost):
       Load OPEN counterparty records on the context with relevance_tier ∈
       (high, medium_active). Cap at COUNTERPARTY_EVAL_BATCH_CAP. Single LLM
       call decides update / close_terminal / close_with_successor / no_change
       per record with a confidence score.

  2. Apply decisions per the confidence routing rules:
       Updates : high → auto-apply (24h Undo); medium → flag medium_active +
                 soft-confirm in Review Queue; low → no change.
       Closes (terminal): high → auto-close; medium → soft-confirm; low → no change.
       Closes (with-successor): requires high on BOTH close AND successor's actor+action;
                 successor below high → downgrade to terminal close (logged).

  3. Coverage Gate: one LLM call asking "is this message fully captured by the
     updated record state, or is there a gap?"

  4. If gap → call the existing detect_commitments with channel=inbound; filter
     output_class=counterparty_commitment; new records subject to stricter
     thresholds (high on actor AND action — COUNTERPARTY_NEW_RECORD_THRESHOLD).

Every pipeline-initiated record change writes a CommitmentEventLog row with
triggeringEventId set to the CounterpartyRecordEvaluation.id. User-initiated
changes have null triggering event id.

Side-effect: flushes/commits the surrounding caller's transaction is NOT this
module's job. The caller (gmail.py) controls the per-email commit boundary.
"""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import structlog
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    ContextActiveState,
    CounterpartyRecordEvaluation,
    DateSource,
    EvaluationDecision,
    OutputClass,
    RelevanceTier,
    UserResponsibilityProfile,
)
from app.services.ai.gemini import _generate, _repair_json
from app.services.ai.invocation_capture import CaptureContext, write_invocation_row
from app.services.detection.completion_service import close_linked_task
from app.services.detection.counterparty_closure_service import route_fulfillment_decision
from app.services.detection.counterparty_prompts import (
    COUNTERPARTY_ACTING_FOR_BLOCK,
    COVERAGE_GATE_PROMPT,
    COVERAGE_GATE_PROMPT_VERSION,
    PER_RECORD_EVALUATION_ACTING_FOR_SUFFIX,
    PER_RECORD_EVALUATION_PROMPT,
    PER_RECORD_EVALUATION_PROMPT_VERSION,
    RESPONSIBILITY_GATE_PROMPT,
    RESPONSIBILITY_GATE_PROMPT_VERSION,
    render_records_block,
)
from app.services.detection.ownership_cache import ownership_cache_key
from app.utils import extract_email_address

logger = structlog.get_logger()


@dataclass
class RecordDecision:
    """Parsed per-record LLM decision (one entry from the batched response)."""
    record_index: int
    decision: EvaluationDecision
    confidence: float
    reasoning: str
    field_updates: Dict[str, Any] = field(default_factory=dict)
    meaningful: bool = True
    successor: Optional[Dict[str, Any]] = None
    fulfilling_evidence: Optional[str] = None   # cited inbound text — required for close_fulfilled
    date_signal: Optional[str] = None           # counterparty-stated new date (Spec 4 date_update_suggested)


@dataclass
class CoverageGateResult:
    decision: str        # "captured" | "gap"
    confidence: float
    reasoning: str
    uncovered_workstream: Optional[str] = None


@dataclass
class ResponsibilityResult:
    """WOO Gate A — who is responsible for this context? (cached on Context)."""
    decision: str        # "user" | "other" | "shared" | "unclear"
    confidence: float
    reasoning: str
    suppressed: bool     # True → skip new-record creation on this context
    # Gate C (v2 project-ownership tag). None = model didn't answer → fail-open.
    project_label: Optional[str] = None
    project_owner: Optional[str] = None
    user_is_owner: Optional[bool] = None
    # What decided it: "detection" (v2.9 tag / seeded slot) | "llm" (standalone Gate C
    # call) | "user" (correction override). Persisted as Commitment.ownership["source"].
    source: Optional[str] = None


@dataclass
class EvaluationResult:
    """Summary of one evaluator run, returned to the caller for logging/telemetry."""
    per_record: List[RecordDecision] = field(default_factory=list)
    applied_count: int = 0          # records actually mutated
    soft_confirm_count: int = 0     # records flagged medium_active for Review Queue
    no_change_count: int = 0
    coverage_gate: Optional[CoverageGateResult] = None
    new_records_created: List[uuid.UUID] = field(default_factory=list)
    evaluation_ids: List[uuid.UUID] = field(default_factory=list)
    skipped_reason: Optional[str] = None


def _parse_json(text: str) -> Optional[dict]:
    """Best-effort JSON parse — strip markdown fences, then try _repair_json. Returns None on failure.

    Gemini frequently wraps JSON responses in ```json ... ``` fences even when
    the prompt asks for JSON-only output. Without stripping, every per-record
    decision was silently dropped in prod (LLM tokens burned for nothing).
    """
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except Exception:
        try:
            return json.loads(_repair_json(cleaned))
        except Exception:
            return None


def _load_open_records(db: Session, context_id) -> List[Commitment]:
    """Open counterparty records on this context, capped by COUNTERPARTY_EVAL_BATCH_CAP.

    Spec: include high + medium_active (skip low_relevance — they are candidate-only
    secondary input, evaluated only when no new record candidate emerges).
    """
    return db.query(Commitment).filter(
        and_(
            Commitment.primaryContextId == context_id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.relevanceTier.in_([
                RelevanceTier.high.value,
                RelevanceTier.medium_active.value,
            ]),
        )
    ).order_by(
        # High tier first, then by recency. So the cap drops oldest medium first.
        Commitment.relevanceTier.asc(),  # 'high' < 'medium_active' lexically — reverse if it ever matters
        Commitment.createdAt.desc(),
    ).limit(settings.COUNTERPARTY_EVAL_BATCH_CAP).all()


def _load_thread_extra_records(
    db: Session,
    user_id,
    thread_id: Optional[str],
    exclude_ids: set,
    context_id=None,
) -> List[Commitment]:
    """v2.7: open WOOs whose sourceThreadId matches the triggering email's thread but
    live on a DIFFERENT context. A same-thread reply is the strongest closure signal,
    yet context linking is exact-address based — a counterparty replying from a new
    address (hiring-relay alias vs real email) lands in a new context and the
    WOO's own context is never evaluated, so it stays open forever. These rows join
    the PER-RECORD evaluation + snooze-wake only — NEVER the Coverage Gate, whose
    "captured" verdict must be judged against the current context's own records
    (a cross-context row could otherwise suppress creation of a genuinely new WOO).
    Tier filter deliberately skipped — which is why `context_id` must exclude the
    triggering context's OWN rows: those are governed by _load_open_records' tier filter.
    Without it a gate-hidden low_relevance row re-entered evaluation here (Oct 2026: a
    hidden "owner ≠ user" ask spawned a visible successor chain)."""
    if not thread_id:
        return []
    filters = [
        Commitment.userId == user_id,
        Commitment.sourceThreadId == thread_id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
    ]
    if context_id is not None:
        filters.append(or_(
            Commitment.primaryContextId.is_(None),
            Commitment.primaryContextId != context_id,
        ))
    rows = db.query(Commitment).filter(and_(*filters)).order_by(Commitment.createdAt.desc()).limit(
        settings.COUNTERPARTY_EVAL_BATCH_CAP
    ).all()
    return [r for r in rows if r.id not in exclude_ids]


def _sender_is_counterparty(sender: Optional[str], record: Commitment) -> bool:
    """True when an inbound sender matches one of a record's listed holders — the counterparty
    (email or domain) or any `extraHolders` entry (UI v4 multi-holder: a reply from any of them
    counts)."""
    if not sender:
        return False
    s = sender.strip().lower()
    if "<" in s and ">" in s:
        s = s[s.find("<") + 1:s.find(">")].strip()
    if "@" not in s:
        return False
    parties = [(record.counterpartyEmailOrDomain or "").strip().lower()] + [
        (h.get("email") or "").strip().lower()
        for h in (getattr(record, "extraHolders", None) or []) if isinstance(h, dict)
    ]
    return any(p and p != "__internal__" and (s == p or s.rsplit("@", 1)[-1] == p) for p in parties)


def _fulfillment_bar(sender: Optional[str], record: Commitment, high: float) -> float:
    """Auto-close bar for a `close_fulfilled` decision: the normal high threshold when a listed
    holder wrote; with ENABLE_COUNTERPARTY_ACTING_FOR, a delivery by anyone else (acting for the
    counterparty) can never clear it — review card at most."""
    if settings.ENABLE_COUNTERPARTY_ACTING_FOR and not _sender_is_counterparty(sender, record):
        return 2.0
    return high


def _wake_snoozed_on_reply(db: Session, *, records: List[Commitment], sender: Optional[str]) -> None:
    """Un-snooze any follow-up whose nextFollowUpAt is in the future when the counterparty
    who owes it replies. Idempotent; deduped per counterparty. Never raises."""
    now = datetime.now(timezone.utc)
    woken: set = set()
    for r in records:
        nfa = r.nextFollowUpAt
        if nfa is not None and nfa.tzinfo is None:
            nfa = nfa.replace(tzinfo=timezone.utc)
        key = (r.counterpartyEmailOrDomain or "").lower()
        if (
            nfa is not None and nfa > now
            and key not in woken
            and _sender_is_counterparty(sender, r)
        ):
            try:
                from app.services.followup.followup_service import wake_followup
                wake_followup(db, commitment=r, actor="system", reason="counterparty_reply")
                woken.add(key)
            except Exception as e:  # noqa: BLE001
                logger.warning("followup_autowake_failed", commitment_id=str(r.id), error=str(e))


def _records_to_prompt_block(records: List[Commitment]) -> List[Dict[str, Any]]:
    """Adapt Commitment rows to the dict shape render_records_block expects."""
    out = []
    for r in records:
        deadlines = r.deadlines or {}
        due = (
            deadlines.get("explicit_deadline")
            or deadlines.get("implied_deadline")
            or deadlines.get("inferred_deadline")
        )
        actor = r.counterpartyName or r.counterpartyEmailOrDomain or "(unknown)"
        out.append({
            "actor": actor,
            "action": r.description or r.title or "(no description)",
            "due_date": due,
            "relevance_tier": r.relevanceTier,
            "source_thread_id": r.sourceThreadId,
        })
    return out


def _parse_per_record_response(
    text: str,
    num_records: int,
) -> List[RecordDecision]:
    """Parse the batched per-record LLM response into RecordDecision objects.

    On parse failure, return an empty list — caller treats this as "no_change for all".
    """
    data = _parse_json(text)
    if not isinstance(data, dict):
        return []
    raw_decisions = data.get("decisions")
    if not isinstance(raw_decisions, list):
        return []

    out: List[RecordDecision] = []
    for d in raw_decisions:
        if not isinstance(d, dict):
            continue
        idx = d.get("record_index")
        if not isinstance(idx, int) or idx < 0 or idx >= num_records:
            continue
        try:
            decision = EvaluationDecision(d.get("decision", "no_change"))
        except ValueError:
            decision = EvaluationDecision.no_change
        try:
            confidence = float(d.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))

        fulfilling_evidence = d.get("fulfilling_evidence")
        if isinstance(fulfilling_evidence, str):
            fulfilling_evidence = fulfilling_evidence.strip()[:1000] or None
        else:
            fulfilling_evidence = None
        date_signal = d.get("date_signal")
        if not (isinstance(date_signal, str) and date_signal.strip()):
            date_signal = None

        out.append(RecordDecision(
            record_index=idx,
            decision=decision,
            confidence=confidence,
            reasoning=str(d.get("reasoning") or "")[:1000],
            field_updates=d.get("field_updates") or {},
            meaningful=bool(d.get("meaningful", True)),
            successor=d.get("successor") if isinstance(d.get("successor"), dict) else None,
            fulfilling_evidence=fulfilling_evidence,
            date_signal=date_signal,
        ))
    return out


def _parse_coverage_gate_response(text: str) -> Optional[CoverageGateResult]:
    data = _parse_json(text)
    if not isinstance(data, dict):
        return None
    decision = data.get("decision")
    if decision not in ("captured", "gap"):
        return None
    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    return CoverageGateResult(
        decision=decision,
        confidence=max(0.0, min(1.0, confidence)),
        reasoning=str(data.get("reasoning") or "")[:1000],
        uncovered_workstream=data.get("uncovered_workstream"),
    )


def _apply_field_updates(record: Commitment, updates: Dict[str, Any]) -> Dict[str, Any]:
    """Apply LLM-suggested field updates to a Commitment in-place.

    Returns a before/after diff dict suitable for event-log payloads.
    """
    diff: Dict[str, Any] = {}

    action = updates.get("action")
    if isinstance(action, str) and action.strip() and action.strip() != record.description:
        diff["description"] = {"before": record.description, "after": action.strip()}
        record.description = action.strip()
        # Keep title in sync if it was derived from description (length-bounded slice).
        if not record.title or record.title == (diff["description"]["before"] or "")[:80]:
            record.title = action.strip()[:80]

    due = updates.get("due_date")
    if isinstance(due, str) and due.strip():
        existing_deadlines = dict(record.deadlines or {})
        # We treat LLM-extracted "due_date" as the explicit signal (T1).
        prior = existing_deadlines.get("explicit_deadline")
        if prior != due:
            existing_deadlines["explicit_deadline"] = due
            record.deadlines = existing_deadlines
            record.dateSource = "explicit"
            diff["due_date"] = {"before": prior, "after": due}

    actors = updates.get("actors")
    if isinstance(actors, list) and actors:
        new_owner = actors[0] if isinstance(actors[0], str) else None
        if new_owner and new_owner != record.owner:
            diff["owner"] = {"before": record.owner, "after": new_owner}
            record.owner = new_owner

    return diff


def _log_evaluation_row(
    db: Session,
    *,
    user_id,
    commitment_id: Optional[uuid.UUID],
    context_id: Optional[uuid.UUID],
    triggering_message_id: Optional[str],
    decision: EvaluationDecision,
    confidence: float,
    invocation_id: Optional[uuid.UUID],
    coverage_gate_fired: bool = False,
    coverage_gate_decision: Optional[str] = None,
    coverage_gate_confidence: Optional[float] = None,
    payload: Optional[dict] = None,
) -> uuid.UUID:
    row = CounterpartyRecordEvaluation(
        id=uuid.uuid4(),
        userId=user_id,
        commitmentId=commitment_id,
        contextId=context_id,
        triggeringMessageId=triggering_message_id,
        evaluationDecision=decision.value,
        decisionConfidence=confidence,
        invocationId=invocation_id,
        coverageGateFired=coverage_gate_fired,
        coverageGateDecision=coverage_gate_decision,
        coverageGateConfidence=coverage_gate_confidence,
        payload=payload,
    )
    db.add(row)
    db.flush()
    return row.id


def _close_record(
    db: Session,
    *,
    record: Commitment,
    user_id,
    triggering_event_id: uuid.UUID,
    closure_subtype: str,
    reasoning: str,
) -> None:
    """Close a record with the given subtype (terminal | with_successor)."""
    record.status = CommitmentStatus.completed
    record.completedAt = datetime.now(timezone.utc)
    record.closureChannel = "counterparty_eval"
    record.triggeringEventId = triggering_event_id
    close_linked_task(db, record, now=record.completedAt)
    evt = (
        CommitmentEventType.counterparty_record_closed_with_successor
        if closure_subtype == "with_successor"
        else CommitmentEventType.counterparty_record_closed_terminal
    )
    db.add(CommitmentEventLog(
        id=uuid.uuid4(),
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=user_id,
        eventType=evt,
        actor="system",
        payload={
            "subtype": closure_subtype,
            "reasoning": reasoning,
            "triggering_event_id": str(triggering_event_id),
        },
    ))


def _update_record(
    db: Session,
    *,
    record: Commitment,
    user_id,
    triggering_event_id: uuid.UUID,
    diff: Dict[str, Any],
    meaningful: bool,
    reasoning: str,
) -> None:
    record.triggeringEventId = triggering_event_id
    db.add(CommitmentEventLog(
        id=uuid.uuid4(),
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=user_id,
        eventType=CommitmentEventType.counterparty_record_updated,
        actor="system",
        payload={
            "meaningful": meaningful,
            "diff": diff,
            "reasoning": reasoning,
            "triggering_event_id": str(triggering_event_id),
        },
    ))


def _demote_to_medium_active(record: Commitment) -> None:
    """Confidence routing: medium-confidence proposed updates flag medium_active.

    The user resolves via the Review Queue (confirm / edit / dismiss).
    """
    if record.relevanceTier != RelevanceTier.medium_active.value:
        record.relevanceTier = RelevanceTier.medium_active.value


def _apply_date_signal(
    db: Session,
    *,
    record: Commitment,
    date_signal: str,
    user_id,
    eval_id: uuid.UUID,
) -> bool:
    """Spec 4 date_update_suggested intake (Spec 2 owns the record).

    Apply a counterparty-stated new commitment date to the record's due date with
    date_source=explicit_counterparty, preserving the prior date in the event log and
    treating it as a meaningful edit (resets the follow-up timer). Returns True if applied.
    """
    deadlines = dict(record.deadlines or {})
    prior = deadlines.get("explicit_deadline")
    if prior == date_signal:
        return False
    deadlines["explicit_deadline"] = date_signal
    record.deadlines = deadlines
    record.dateSource = DateSource.explicit_counterparty.value
    record.triggeringEventId = eval_id
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=user_id,
        eventType=CommitmentEventType.date_update_suggested,
        actor="system",
        payload={
            "suggested_date": date_signal,
            "prior_date": prior,
            "date_source": DateSource.explicit_counterparty.value,
            "triggering_event_id": str(eval_id),
            "meaningful": True,  # resets the follow-up timer
        },
    ))
    return True


async def evaluate_counterparty_records(
    db: Session,
    *,
    user_id,
    context: Context,
    triggering_message_id: Optional[str],
    triggering_message_body: str,
    triggering_message_from: str,
    triggering_message_to: str,
    triggering_message_subject: str,
    triggering_message_sent_at: Optional[datetime],
    user_name: str,
    user_email: str,
    org_domains: List[str],
    triggering_thread_id: Optional[str] = None,
    capture: Optional[CaptureContext] = None,
    triggering_message_cc: str = "",
) -> EvaluationResult:
    """Run the full per-record evaluation + Coverage Gate + (optional) new-record evaluation.

    Caller (gmail.py) supplies all message + user identity context. The function
    operates only on the given context's open counterparty records; it does NOT
    walk to other contexts.

    Skips early when the feature flag is off, or when there are no open records
    AND the message doesn't pass the Coverage Gate (handled inside).
    """
    result = EvaluationResult()

    if context is None:
        result.skipped_reason = "no_context"
        return result

    # Pre-check: context active determination — closed contexts swallow inbound mail.
    # Reactivation routing happens in context_state.find_or_create_for_inbound; that
    # caller-side step decides whether `context` here is the active one. We don't
    # second-guess it; if the caller hands us a closed context we still skip.
    if context.activeState == ContextActiveState.closed.value:
        result.skipped_reason = "context_closed"
        return result

    context_records = _load_open_records(db, context.id)
    # v2.7 thread union — closes alias-reply WOOs stranded on other contexts. Feeds
    # per-record evaluation + wake ONLY; the Coverage Gate below stays context-scoped.
    records = context_records + _load_thread_extra_records(
        db, user_id, triggering_thread_id,
        exclude_ids={r.id for r in context_records}, context_id=context.id,
    )

    # Auto-wake: a reply FROM the counterparty un-snoozes any follow-up the user snoozed
    # (nextFollowUpAt pushed into the future). The reason to wait is gone, so resurface it.
    _wake_snoozed_on_reply(db, records=records, sender=triggering_message_from)

    # Always run per-record evaluation OR Coverage Gate. With no records, skip per-record
    # and run a synthesized Coverage Gate that defaults to "gap" so new-record detection runs.
    if records:
        per_record_decisions, per_record_invocation_id = await _run_per_record_evaluation(
            db=db,
            user_id=user_id,
            context=context,
            records=records,
            triggering_message_id=triggering_message_id,
            triggering_message_body=triggering_message_body,
            triggering_message_from=triggering_message_from,
            triggering_message_to=triggering_message_to,
            triggering_message_subject=triggering_message_subject,
            triggering_message_sent_at=triggering_message_sent_at,
            user_name=user_name,
            user_email=user_email,
            org_domains=org_domains,
            capture=capture,
        )
        result.per_record = per_record_decisions

        # Apply per-record decisions per confidence routing rules.
        for decision in per_record_decisions:
            if decision.record_index >= len(records):
                continue
            record = records[decision.record_index]
            eval_id = _apply_decision_to_record(
                db=db,
                user_id=user_id,
                record=record,
                decision=decision,
                triggering_message_id=triggering_message_id,
                triggering_thread_id=triggering_thread_id,
                triggering_message_from=triggering_message_from,
                triggering_message_subject=triggering_message_subject,
                invocation_id=per_record_invocation_id,
                result=result,
            )
            if eval_id:
                result.evaluation_ids.append(eval_id)

    # Coverage Gate decides whether to run new-record evaluation. Context-scoped
    # rows ONLY — a cross-context thread-union row must not mark a new ask on THIS
    # context as "captured" (which would silently skip new-record creation).
    coverage_gate = await _run_coverage_gate(
        db=db,
        user_id=user_id,
        context=context,
        records=context_records,
        triggering_message_id=triggering_message_id,
        triggering_message_body=triggering_message_body,
        triggering_message_from=triggering_message_from,
        triggering_message_subject=triggering_message_subject,
        user_name=user_name,
        user_email=user_email,
        capture=capture,
    )
    result.coverage_gate = coverage_gate

    # WOO Gate A — responsibility gate. If this context is clearly someone else's, do NOT
    # run the "waiting on others" creation workflow (per-record updates/closes above still
    # ran). Cached on the context; fail-open. The decision is recoverable via the
    # suppressed-WOO review path (a user Restore sets an override).
    responsibility = await assess_context_responsibility(
        db,
        user_id=user_id,
        context=context,
        triggering_message_id=triggering_message_id,
        triggering_message_body=triggering_message_body,
        triggering_message_from=triggering_message_from,
        triggering_message_to=triggering_message_to,
        triggering_message_subject=triggering_message_subject,
        user_name=user_name,
        user_email=user_email,
        org_domains=org_domains,
        capture=capture,
        triggering_message_cc=triggering_message_cc,
    )

    # Coverage Gate decision threshold — spec: below confidence defaults to captured.
    should_run_new_record_eval = (
        not responsibility.suppressed
        and coverage_gate is not None
        and coverage_gate.decision == "gap"
        and coverage_gate.confidence >= settings.COVERAGE_GATE_THRESHOLD
    )

    if should_run_new_record_eval:
        new_ids = await _run_new_record_evaluation(
            db=db,
            user_id=user_id,
            context=context,
            triggering_message_id=triggering_message_id,
            triggering_message_body=triggering_message_body,
            triggering_message_from=triggering_message_from,
            triggering_message_to=triggering_message_to,
            triggering_message_subject=triggering_message_subject,
            user_name=user_name,
            user_email=user_email,
            org_domains=org_domains,
            capture=capture,
            coverage_gate=coverage_gate,
            triggering_thread_id=triggering_thread_id,
            triggering_message_cc=triggering_message_cc,
        )
        result.new_records_created.extend(new_ids)

    logger.info(
        "counterparty_evaluation_complete",
        context_id=str(context.id),
        records_evaluated=len(result.per_record),
        applied=result.applied_count,
        soft_confirm=result.soft_confirm_count,
        new_records=len(result.new_records_created),
        coverage_gate=coverage_gate.decision if coverage_gate else None,
    )
    return result


async def _run_per_record_evaluation(
    db: Session,
    *,
    user_id,
    context: Context,
    records: List[Commitment],
    triggering_message_id: Optional[str],
    triggering_message_body: str,
    triggering_message_from: str,
    triggering_message_to: str,
    triggering_message_subject: str,
    triggering_message_sent_at: Optional[datetime],
    user_name: str,
    user_email: str,
    org_domains: List[str],
    capture: Optional[CaptureContext],
) -> Tuple[List[RecordDecision], Optional[uuid.UUID]]:
    """Single batched LLM call to evaluate all records. Returns (decisions, invocation_id)."""
    record_dicts = _records_to_prompt_block(records)
    prompt = PER_RECORD_EVALUATION_PROMPT.format(
        user_name=user_name,
        user_email=user_email,
        org_domains=", ".join(org_domains) if org_domains else "(none)",
        context_name=context.name or "(unnamed)",
        context_type=context.type.value if context.type else "(unknown)",
        context_stage=context.stage or "(unknown)",
        from_address=triggering_message_from,
        to_address=triggering_message_to,
        subject=triggering_message_subject,
        sent_date=triggering_message_sent_at.isoformat() if triggering_message_sent_at else "(unknown)",
        message_body=triggering_message_body[:3000],
        records_block=render_records_block(record_dicts),
    )
    prompt_version = PER_RECORD_EVALUATION_PROMPT_VERSION
    if settings.ENABLE_COUNTERPARTY_ACTING_FOR and any(
        not _sender_is_counterparty(triggering_message_from, r) for r in records
    ):
        prompt += COUNTERPARTY_ACTING_FOR_BLOCK
        prompt_version += PER_RECORD_EVALUATION_ACTING_FOR_SUFFIX

    response_text: Optional[str] = None
    model_name: Optional[str] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    success = True
    error_message: Optional[str] = None
    decisions: List[RecordDecision] = []

    try:
        response = _generate(prompt)
        response_text = response.text
        model_name = response.model_name
        latency_ms = response.latency_ms
        prompt_tokens = response.prompt_tokens
        response_tokens = response.response_tokens
        decisions = _parse_per_record_response(response_text, num_records=len(records))
    except Exception as e:
        success = False
        error_message = str(e)
        logger.warning("per_record_evaluation_failed", error=error_message)

    invocation_id: Optional[uuid.UUID] = None
    if capture is not None:
        row = write_invocation_row(
            capture.db,
            user_id=user_id,
            call_site="counterparty_evaluator.per_record",
            prompt_version=prompt_version,
            prompt_text=prompt,
            response_text=response_text,
            model_name=model_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            response_tokens=response_tokens,
            success=success,
            error_message=error_message,
            email_processed_id=capture.email_processed_id,
        )
        if row is not None:
            invocation_id = row.id

    return decisions, invocation_id


def _apply_decision_to_record(
    db: Session,
    *,
    user_id,
    record: Commitment,
    decision: RecordDecision,
    triggering_message_id: Optional[str],
    triggering_thread_id: Optional[str] = None,
    triggering_message_from: Optional[str] = None,
    triggering_message_subject: Optional[str] = None,
    invocation_id: Optional[uuid.UUID],
    result: EvaluationResult,
) -> Optional[uuid.UUID]:
    """Apply confidence routing rules to a single per-record decision. Writes an
    evaluation row + appropriate event-log entries. Returns the evaluation row id."""
    high = settings.COUNTERPARTY_UPDATE_THRESHOLD_HIGH
    med = settings.COUNTERPARTY_UPDATE_THRESHOLD_MEDIUM

    # Log evaluation row first so triggering_event_id can reference it.
    eval_id = _log_evaluation_row(
        db,
        user_id=user_id,
        commitment_id=record.id,
        context_id=record.primaryContextId,
        triggering_message_id=triggering_message_id,
        decision=decision.decision,
        confidence=decision.confidence,
        invocation_id=invocation_id,
        payload={
            "reasoning": decision.reasoning,
            "field_updates": decision.field_updates,
            "meaningful": decision.meaningful,
            "successor": decision.successor,
        },
    )

    # Spec 4 date_update_suggested — a counterparty-stated new date applies to records
    # that stay open (not to fulfillment/reshape closes). Spec 2 owns the record edit.
    if decision.date_signal and decision.decision in (
        EvaluationDecision.no_change, EvaluationDecision.update,
    ):
        _apply_date_signal(
            db, record=record, date_signal=decision.date_signal,
            user_id=user_id, eval_id=eval_id,
        )

    if decision.decision == EvaluationDecision.no_change:
        result.no_change_count += 1
        return eval_id

    if decision.decision == EvaluationDecision.update:
        if decision.confidence >= high:
            diff = _apply_field_updates(record, decision.field_updates)
            if diff:
                _update_record(
                    db,
                    record=record,
                    user_id=user_id,
                    triggering_event_id=eval_id,
                    diff=diff,
                    meaningful=decision.meaningful,
                    reasoning=decision.reasoning,
                )
                result.applied_count += 1
        elif decision.confidence >= med:
            _demote_to_medium_active(record)
            result.soft_confirm_count += 1
        # else low → no change
        return eval_id

    if decision.decision == EvaluationDecision.close_fulfilled:
        # Spec 4 — fulfillment routing (Channel 2). Owned by the Counterparty Commitment
        # Completion Detection spec, not produced as a terminal close here. Evidence-
        # grounded: high → auto-close (Undo Window); low → closure_pending_review card;
        # no cited evidence → no change (treated as still_open).
        outcome = route_fulfillment_decision(
            db,
            record=record,
            confidence=decision.confidence,
            fulfilling_evidence=decision.fulfilling_evidence,
            reasoning=decision.reasoning,
            artifact_id=triggering_message_id,
            triggering_event_id=eval_id,
            high_threshold=_fulfillment_bar(triggering_message_from, record, high),
        )
        if outcome == "auto_closed":
            result.applied_count += 1
        elif outcome == "closure_pending_review":
            result.soft_confirm_count += 1
        return eval_id

    if decision.decision in (EvaluationDecision.close_moot, EvaluationDecision.close_terminal):
        # Non-fulfillment terminal close (ask cancelled / moot). close_terminal is a
        # deprecated alias retained for back-compat; fulfillment is handled above.
        if decision.confidence >= high:
            _close_record(
                db,
                record=record,
                user_id=user_id,
                triggering_event_id=eval_id,
                closure_subtype="terminal",
                reasoning=decision.reasoning,
            )
            result.applied_count += 1
        elif decision.confidence >= med:
            _demote_to_medium_active(record)
            result.soft_confirm_count += 1
        return eval_id

    if decision.decision == EvaluationDecision.close_with_successor:
        # Requires high confidence on close AND on successor actor + action.
        succ = decision.successor or {}
        actor_conf = float(succ.get("actor_confidence", 0.0) or 0.0)
        action_conf = float(succ.get("action_confidence", 0.0) or 0.0)
        if decision.confidence >= high and actor_conf >= high and action_conf >= high:
            _close_record(
                db,
                record=record,
                user_id=user_id,
                triggering_event_id=eval_id,
                closure_subtype="with_successor",
                reasoning=decision.reasoning,
            )
            _spawn_successor_record(
                db,
                user_id=user_id,
                predecessor=record,
                successor=succ,
                triggering_event_id=eval_id,
                triggering_thread_id=triggering_thread_id,
                triggering_source_id=triggering_message_id,
                triggering_source_ref=triggering_message_subject,
                triggering_source_sender=triggering_message_from,
            )
            result.applied_count += 1
        elif decision.confidence >= high:
            # Successor below high → downgrade to terminal close (let next inbound trigger fresh detection).
            _close_record(
                db,
                record=record,
                user_id=user_id,
                triggering_event_id=eval_id,
                closure_subtype="terminal",
                reasoning=f"downgraded from with_successor (successor confidence too low): {decision.reasoning}",
            )
            result.applied_count += 1
        elif decision.confidence >= med:
            _demote_to_medium_active(record)
            result.soft_confirm_count += 1
        return eval_id

    return eval_id


def _successor_counterparty_email(predecessor: Commitment, actor: str) -> Optional[str]:
    """Address for a spawned successor. Same person as the predecessor (same name, first
    name, or address) → keep the address. A hand-off to somebody else ("I'll ask Tina to
    coordinate the bookings") keeps only the domain: reply matching (_sender_is_counterparty)
    still works, and the ownership override slot / dismiss hint stop landing on the wrong
    person. An actor given as an address is used as-is."""
    prev = (predecessor.counterpartyEmailOrDomain or "").strip()
    a = (actor or "").strip().lower()
    if "@" in a:
        return actor.strip()
    name = (predecessor.counterpartyName or "").strip().lower()
    if not prev or not a or not name or a == name or a == prev.lower() or prev == "__internal__":
        return predecessor.counterpartyEmailOrDomain
    if a in name.split() or a.split()[0] == name.split()[0]:
        return predecessor.counterpartyEmailOrDomain
    return prev.rsplit("@", 1)[-1] if "@" in prev else prev


def _spawn_successor_record(
    db: Session,
    *,
    user_id,
    predecessor: Commitment,
    successor: Dict[str, Any],
    triggering_event_id: uuid.UUID,
    triggering_thread_id: Optional[str] = None,
    triggering_source_id: Optional[str] = None,
    triggering_source_ref: Optional[str] = None,
    triggering_source_sender: Optional[str] = None,
) -> Optional[uuid.UUID]:
    """Create a successor counterparty record on the same context.

    Silent duplication suppression: if any current record on the context has the
    same counterparty AND its description is semantically similar (above threshold),
    we do NOT spawn — duplication-check returns and the closing record closes normally.

    Uses difflib.SequenceMatcher for v1 similarity (embedding-based is future work).
    """
    import difflib

    action_text = (successor.get("action") or "").strip()
    actor = (successor.get("actor") or "").strip()
    if not action_text or not actor:
        return None

    # Silent duplication check against current records on the same context with same counterparty.
    similar = db.query(Commitment).filter(
        and_(
            Commitment.userId == user_id,
            Commitment.primaryContextId == predecessor.primaryContextId,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.counterpartyEmailOrDomain == (predecessor.counterpartyEmailOrDomain or actor),
        )
    ).all()
    threshold = settings.DUPLICATION_SIMILARITY_THRESHOLD
    for existing in similar:
        ratio = difflib.SequenceMatcher(None, action_text.lower(), (existing.description or "").lower()).ratio()
        if ratio >= threshold:
            logger.info(
                "successor_silently_suppressed_dedup",
                predecessor_id=str(predecessor.id),
                similar_id=str(existing.id),
                similarity=ratio,
            )
            return None

    chain_id = predecessor.lineageChainId or predecessor.id
    new_row = Commitment(
        id=uuid.uuid4(),
        userId=user_id,
        primaryContextId=predecessor.primaryContextId,
        type=predecessor.type,
        direction=predecessor.direction,
        explicitOrImplicit=predecessor.explicitOrImplicit,
        description=action_text,
        sourceText=predecessor.sourceText,
        status=CommitmentStatus.detected,
        sourceType=predecessor.sourceType,
        # A fix: attribute the successor to the TRIGGERING message/thread (the new email
        # that superseded the predecessor), not the predecessor's — else the WOO surfaces
        # on the wrong (old) thread. Fall back to the predecessor for legacy callers.
        sourceId=triggering_source_id or predecessor.sourceId,
        title=action_text[:80],
        estimatedMinutes=predecessor.estimatedMinutes,
        sourceRef=triggering_source_ref or predecessor.sourceRef,
        sourceThreadId=triggering_thread_id or predecessor.sourceThreadId,
        sourceSender=triggering_source_sender or predecessor.sourceSender,
        dealId=predecessor.dealId,
        outputClass=OutputClass.counterparty_commitment,
        counterpartyName=successor.get("actor") or predecessor.counterpartyName,
        counterpartyEmailOrDomain=_successor_counterparty_email(predecessor, actor),
        counterpartyKind=predecessor.counterpartyKind,
        # A reshaped ask is the same project on the same thread with the same people: the
        # Gate B/C verdict carries over unchanged (no re-run). Before Oct 2026 a successor
        # was always `high` with no verdict, so a hidden "owner ≠ user" chain resurfaced as
        # a visible WOO whose dismiss dialog had no project/owner to show.
        relevanceTier=(
            predecessor.relevanceTier if predecessor.suppressedByGate else RelevanceTier.high.value
        ),
        suppressedByGate=predecessor.suppressedByGate,
        ownership=dict(predecessor.ownership) if isinstance(predecessor.ownership, dict) else None,
        confidence=dict(predecessor.confidence) if isinstance(predecessor.confidence, dict) else None,
        flags=list(predecessor.flags) if isinstance(predecessor.flags, list) else None,
        detectionReasoning=predecessor.detectionReasoning,
        triggeringEventId=triggering_event_id,
        lineageChainId=chain_id,
        lineageGeneration=min((predecessor.lineageGeneration or 0) + 2, 2),
        deadlines={"explicit_deadline": successor.get("due_date")} if successor.get("due_date") else None,
        dateSource="explicit" if successor.get("due_date") else None,
    )
    db.add(new_row)
    db.flush()
    db.add(CommitmentEventLog(
        id=uuid.uuid4(),
        commitmentId=new_row.id,
        contextId=new_row.primaryContextId,
        userId=user_id,
        eventType=CommitmentEventType.partial_response_successor_spawned,
        actor="system",
        payload={
            "predecessor_id": str(predecessor.id),
            "lineage_chain_id": str(chain_id),
            "lineage_generation": new_row.lineageGeneration,
            "triggering_event_id": str(triggering_event_id),
        },
    ))
    return new_row.id


async def _run_coverage_gate(
    db: Session,
    *,
    user_id,
    context: Context,
    records: List[Commitment],
    triggering_message_id: Optional[str],
    triggering_message_body: str,
    triggering_message_from: str,
    triggering_message_subject: str,
    user_name: str,
    user_email: str,
    capture: Optional[CaptureContext],
) -> Optional[CoverageGateResult]:
    record_dicts = _records_to_prompt_block(records)
    prompt = COVERAGE_GATE_PROMPT.format(
        user_name=user_name,
        user_email=user_email,
        context_name=context.name or "(unnamed)",
        context_type=context.type.value if context.type else "(unknown)",
        from_address=triggering_message_from,
        subject=triggering_message_subject,
        message_body=triggering_message_body[:2500],
        records_block=render_records_block(record_dicts),
    )

    response_text: Optional[str] = None
    model_name: Optional[str] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    success = True
    error_message: Optional[str] = None
    parsed: Optional[CoverageGateResult] = None

    try:
        response = _generate(prompt)
        response_text = response.text
        model_name = response.model_name
        latency_ms = response.latency_ms
        prompt_tokens = response.prompt_tokens
        response_tokens = response.response_tokens
        parsed = _parse_coverage_gate_response(response_text)
    except Exception as e:
        success = False
        error_message = str(e)
        logger.warning("coverage_gate_failed", error=error_message)

    invocation_id: Optional[uuid.UUID] = None
    if capture is not None:
        row = write_invocation_row(
            capture.db,
            user_id=user_id,
            call_site="counterparty_evaluator.coverage_gate",
            prompt_version=COVERAGE_GATE_PROMPT_VERSION,
            prompt_text=prompt,
            response_text=response_text,
            model_name=model_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            response_tokens=response_tokens,
            success=success,
            error_message=error_message,
            email_processed_id=capture.email_processed_id,
        )
        if row is not None:
            invocation_id = row.id

    # Always log a coverage_gate evaluation row — even on failure — for training data.
    db.add(CounterpartyRecordEvaluation(
        id=uuid.uuid4(),
        userId=user_id,
        commitmentId=None,
        contextId=context.id,
        triggeringMessageId=triggering_message_id,
        evaluationDecision="coverage_gate",
        decisionConfidence=parsed.confidence if parsed else None,
        invocationId=invocation_id,
        coverageGateFired=True,
        coverageGateDecision=parsed.decision if parsed else None,
        coverageGateConfidence=parsed.confidence if parsed else None,
        payload={
            "reasoning": parsed.reasoning if parsed else None,
            "uncovered_workstream": parsed.uncovered_workstream if parsed else None,
            "parsed": parsed is not None,
        },
    ))

    # Default below-threshold to captured.
    if parsed is None:
        return CoverageGateResult(
            decision="captured",
            confidence=0.0,
            reasoning="coverage_gate parse failure — defaulting to captured",
        )
    if parsed.confidence < settings.COVERAGE_GATE_THRESHOLD and parsed.decision == "gap":
        # Below threshold AND model said gap → conservative default captured.
        return CoverageGateResult(
            decision="captured",
            confidence=parsed.confidence,
            reasoning=f"below threshold — defaulting from gap to captured ({parsed.reasoning})",
        )
    return parsed


def _format_responsibility_profile(profile: Optional[UserResponsibilityProfile]) -> str:
    """Compact render of the user's responsibility profile for the Gate A prompt."""
    if profile is None:
        return "(none provided)"
    parts: List[str] = []
    if profile.roleDescription:
        parts.append(f"Role: {profile.roleDescription}")
    if profile.coreAreas:
        parts.append(f"Core areas: {', '.join(str(a) for a in profile.coreAreas)}")
    if profile.quarterlyPriorities:
        parts.append(f"Quarterly priorities: {', '.join(str(p) for p in profile.quarterlyPriorities)}")
    if isinstance(profile.reportingStructure, dict):
        rt = profile.reportingStructure.get("reports_to") or {}
        if rt:
            parts.append(f"Reports to: {rt.get('name', 'Unknown')} ({rt.get('title', '')})")
    return "\n".join(parts) if parts else "(none provided)"


def _parse_responsibility_response(text: str) -> Optional[Dict[str, Any]]:
    data = _parse_json(text)
    if not isinstance(data, dict):
        return None
    decision = data.get("decision")
    if decision not in ("user", "other", "shared", "unclear"):
        return None
    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    # v2 project-ownership tag — all optional; None = fail-open downstream.
    user_is_owner = data.get("user_is_owner")
    if not isinstance(user_is_owner, bool):
        user_is_owner = None
    return {
        "decision": decision,
        "confidence": confidence,
        "reasoning": str(data.get("reasoning") or "")[:1000],
        "project_label": str(data.get("project_label") or "")[:120] or None,
        "project_owner": str(data.get("project_owner") or "")[:120] or None,
        "user_is_owner": user_is_owner,
    }


def _override_active(entry: dict) -> bool:
    """A per-counterparty user override (written on a WOO dismiss correction) wins over
    re-evaluation for WOO_OWNERSHIP_OVERRIDE_TTL_DAYS, then expires like any slot."""
    if not entry.get("override"):
        return False
    ev = entry.get("evaluatedAt")
    if not isinstance(ev, str):
        return False
    try:
        ev_dt = datetime.fromisoformat(ev)
    except ValueError:
        return False
    if ev_dt.tzinfo is None:
        ev_dt = ev_dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - ev_dt < timedelta(days=settings.WOO_OWNERSHIP_OVERRIDE_TTL_DAYS)


def _responsibility_from_cache(cached: dict) -> ResponsibilityResult:
    decision = cached.get("decision") or "unclear"
    try:
        confidence = float(cached.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    user_is_owner = cached.get("user_is_owner")
    if not isinstance(user_is_owner, bool):
        user_is_owner = None
    # A user Restore ("override") permanently un-suppresses this context.
    if cached.get("override"):
        return ResponsibilityResult(
            decision, confidence, "user override", suppressed=False,
            project_label=cached.get("project_label"),
            project_owner=cached.get("project_owner"),
            user_is_owner=True,  # override also un-skips Gate C
        )
    suppressed = (
        decision == "other"
        and confidence >= settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD
    )
    return ResponsibilityResult(
        decision, confidence, cached.get("reasoning") or "", suppressed,
        project_label=cached.get("project_label"),
        project_owner=cached.get("project_owner"),
        user_is_owner=user_is_owner,
    )


def _should_skip_by_ownership(responsibility: Optional[ResponsibilityResult]) -> bool:
    """Gate C — the user is confidently NOT the owner of the project this commitment
    belongs to (_apply_ownership_gate hides the WOO, recoverable — inbound and the user's
    own outbound asks alike since Sep 22 2026). Fail-open on everything else (flag off,
    no result, model didn't answer, low confidence)."""
    if not getattr(settings, "ENABLE_WOO_OWNERSHIP_GATE", False):
        return False
    if responsibility is None or responsibility.user_is_owner is not False:
        return False
    return responsibility.confidence >= settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD


def _apply_ownership_gate(
    db: Session,
    *,
    created: Commitment,
    verdict: Optional[ResponsibilityResult],
    atomic,
    user_id,
    context_id,
    triggering_message_id: Optional[str],
    source: str,
    hide: bool,
) -> bool:
    """WOO Gate C, after persist. A confident not-owner verdict never deletes the row:
    with hide=True (every production path — inbound and the user's own outbound asks;
    founders' rule Sep 22 2026: owner ≠ user → no WOO) it demotes it like Gate B —
    low_relevance + suppressedByGate="ownership", listed + restorable on the suppressed-WOO
    review path. hide=False writes the ownership_gate eval row as a label only (`advisory`
    in the payload = not enforced). Returns True when the row was hidden."""
    if verdict is None or not _should_skip_by_ownership(verdict):
        return False
    db.add(CounterpartyRecordEvaluation(
        id=uuid.uuid4(),
        userId=user_id,
        commitmentId=created.id,
        contextId=context_id,
        triggeringMessageId=triggering_message_id,
        evaluationDecision="ownership_gate",
        decisionConfidence=verdict.confidence,
        invocationId=None,
        payload={
            "gate": "ownership",
            "source": source,
            "advisory": not hide,
            # "detection" = v2.9 tag / seeded slot; "llm" = standalone Gate C; "user" = override.
            "decided_by": verdict.source or "llm",
            "project_label": verdict.project_label,
            "project_owner": verdict.project_owner,
            "description": (getattr(atomic, "description", "") or "")[:200],
            "counterparty": getattr(atomic, "counterparty_name", None)
            or getattr(atomic, "counterparty_email_or_domain", None),
        },
    ))
    if hide:
        created.relevanceTier = RelevanceTier.low_relevance.value
        created.suppressedByGate = "ownership"
    logger.info(
        "woo_ownership_hidden" if hide else "woo_ownership_advisory",
        commitment_id=str(created.id),
        source=source,
        project_owner=verdict.project_owner,
        confidence=verdict.confidence,
        description=(getattr(atomic, "description", "") or "")[:80],
    )
    return hide


def _write_ownership_slot(
    context: Context,
    key: str,
    *,
    project_label: Optional[str],
    project_owner: Optional[str],
    user_is_owner: Optional[bool],
    confidence: float,
    reasoning: str,
    source: str = "llm",
    prior: Optional[dict] = None,
) -> None:
    """Write one Gate C per-counterparty slot on Context.responsibilityAssessment.
    `source` = "llm" (standalone Gate C call) | "detection" (v2.9 tag from the main
    detector). Gate A top-level keys and sibling slots are carried over untouched; user
    overrides (`override`) sort last so the bloat guard never evicts them. `prior` lets the
    LLM path pass its legacy-key-stripped dict; otherwise the current column value is used."""
    if prior is None:
        prior = (
            context.responsibilityAssessment
            if isinstance(context.responsibilityAssessment, dict) else {}
        )
    ownership = dict(prior.get("ownership") or {})
    current = ownership.get(key)
    if isinstance(current, dict) and _override_active(current):
        return  # a user correction is never overwritten by a model verdict
    ownership[key] = {
        "project_label": project_label,
        "project_owner": project_owner,
        "user_is_owner": user_is_owner,
        "confidence": confidence,
        "reasoning": reasoning,
        "evaluatedAt": datetime.now(timezone.utc).isoformat(),
        "source": source,
    }
    if len(ownership) > 20:  # ponytail: JSONB bloat guard, oldest evicted
        # User overrides sort last so the [-20:] keep-slice never drops them.
        ownership = dict(sorted(
            ownership.items(),
            key=lambda kv: (bool(kv[1].get("override")), kv[1].get("evaluatedAt") or ""),
        )[-20:])
    context.responsibilityAssessment = {**prior, "ownership": ownership}


def _slot_is_fresh(entry: dict) -> bool:
    ev = entry.get("evaluatedAt")
    if not isinstance(ev, str):
        return False
    try:
        ev_dt = datetime.fromisoformat(ev)
    except ValueError:
        return False
    if ev_dt.tzinfo is None:
        ev_dt = ev_dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - ev_dt < timedelta(days=settings.WOO_RESPONSIBILITY_CACHE_DAYS)


_LABEL_STOPWORDS = frozenset({
    "a", "an", "the", "of", "for", "and", "with", "on", "to", "in", "at", "by",
    "project", "deal", "request", "inquiry", "setup", "re", "fwd",
})


def _label_tokens(label: Optional[str]) -> set:
    return {
        t for t in re.findall(r"[a-z0-9]+", (label or "").lower())
        if len(t) > 1 and t not in _LABEL_STOPWORDS
    }


def _project_matches(slot_label: Optional[str], atomic_label: Optional[str]) -> bool:
    """Do two project labels name the same workstream? Token Jaccard >= 0.5 after dropping
    stopwords; unknown on either side = match (the old per-counterparty behaviour).
    ponytail: string overlap, no LLM; swap for embedding similarity if labels drift."""
    a, b = _label_tokens(slot_label), _label_tokens(atomic_label)
    if not a or not b:
        return True
    return len(a & b) / len(a | b) >= 0.5


def _slot_applies(entry: dict, atomic_label: Optional[str], thread_id: Optional[str] = None) -> bool:
    """A cached verdict is about ONE project, and one person owns several. Prod, Sep 2026:
    Rafael's "Employee Travel Account Setup" not-owner slot killed every later ask to Rafael
    for a week (handbook, ATA carnet, channel swap); then Maya's "Conference Selection
    Workflow" owner=True slot labelled Jordan's ">160 channels" ask with the wrong project.
    So ANY slot decides an atomic only on the same project (token overlap on project_label);
    a mismatch is a cache miss and THIS email gets its own verdict. A user override is
    scoped to the thread it was made on (`thread_id`) or to a matching project label —
    never to the person's other projects."""
    if entry.get("override"):
        slot_thread = entry.get("thread_id")
        if thread_id and slot_thread and slot_thread == thread_id:
            return True
        slot_label = entry.get("project_label")
        return bool(slot_label) and bool(atomic_label) and _project_matches(slot_label, atomic_label)
    return _project_matches(entry.get("project_label"), atomic_label)


def _atomic_project_label(atomic) -> Optional[str]:
    """v2.9 tag label when present, else the v2.8 context_label the detector always emits."""
    return getattr(atomic, "project_label", None) or getattr(atomic, "context_label", None)


def _result_from_slot(entry: dict) -> Optional[ResponsibilityResult]:
    uio = entry.get("user_is_owner")
    if not isinstance(uio, bool):
        return None
    try:
        conf = float(entry.get("confidence") or 0.0)
    except (TypeError, ValueError):
        conf = 0.0
    return ResponsibilityResult(
        "user" if uio else "other", conf, str(entry.get("reasoning") or ""), suppressed=False,
        project_label=entry.get("project_label"), project_owner=entry.get("project_owner"),
        user_is_owner=uio, source=entry.get("source") or "llm",
    )


def record_detection_ownership_tag(
    db: Session,
    *,
    user_id,
    context: Optional[Context],
    atomic,
    triggering_message_id: Optional[str],
    source: str,
    triggering_thread_id: Optional[str] = None,
) -> Optional[ResponsibilityResult]:
    """Detection v2.9 — consume the ownership tag the main detector emitted on `atomic`
    (project_label / project_owner / user_is_owner / ownership_confidence).

    Precedence for this counterparty's cache slot:
      1. a user correction (`override`) for THIS thread / project → return None so the
         caller's normal cache read (assess_context_responsibility) honours it — the user
         always wins; an override about another thread is ignored here (and never
         overwritten — see _write_ownership_slot);
      2. an existing FRESH slot ON THE SAME PROJECT at least as confident as the new tag →
         reuse it, no write (an inbound email that saw the whole ask outranks a
         quote-stripped "go ahead"); a not-owner slot about another project never applies;
      3. a tag below DETECTION_OWNERSHIP_TRUST_MIN → None (standalone Gate C runs as today);
      4. otherwise write the tag (source="detection") + a responsibility_gate eval row.
    Returns None when there is no tag / no context / no counterparty key, so the caller
    falls back to the standalone Gate C LLM path."""
    if context is None or getattr(atomic, "user_is_owner", None) is None:
        return None
    key = ownership_cache_key(
        getattr(atomic, "counterparty_email_or_domain", None),
        getattr(atomic, "counterparty_name", None),
    )
    if key is None:
        return None
    confidence = float(getattr(atomic, "ownership_confidence", None) or 0.0)
    ra = context.responsibilityAssessment if isinstance(context.responsibilityAssessment, dict) else {}
    existing = (ra.get("ownership") or {}).get(key)
    if isinstance(existing, dict):
        if existing.get("override"):
            if _slot_applies(existing, _atomic_project_label(atomic), triggering_thread_id):
                return None
        elif _slot_is_fresh(existing) and _slot_applies(existing, _atomic_project_label(atomic)):
            try:
                existing_conf = float(existing.get("confidence") or 0.0)
            except (TypeError, ValueError):
                existing_conf = 0.0
            if existing_conf >= confidence:
                reused = _result_from_slot(existing)
                if reused is not None:
                    return reused
    # Weak tags never decide and never shadow: below the trust floor the caller falls
    # through to the standalone Gate C call exactly as before the flag.
    if confidence < float(getattr(settings, "DETECTION_OWNERSHIP_TRUST_MIN", 0.75)):
        return None
    user_is_owner = bool(atomic.user_is_owner)
    reasoning = "detection-emitted ownership tag"
    _write_ownership_slot(
        context, key,
        project_label=getattr(atomic, "project_label", None),
        project_owner=getattr(atomic, "project_owner", None),
        user_is_owner=user_is_owner,
        confidence=confidence, reasoning=reasoning, source="detection",
    )
    db.add(CounterpartyRecordEvaluation(
        id=uuid.uuid4(),
        userId=user_id,
        commitmentId=None,
        contextId=context.id,
        triggeringMessageId=triggering_message_id,
        evaluationDecision="responsibility_gate",
        decisionConfidence=confidence,
        invocationId=None,
        payload={
            "decision": "user" if user_is_owner else "other",
            "reasoning": reasoning,
            "project_label": getattr(atomic, "project_label", None),
            "project_owner": getattr(atomic, "project_owner", None),
            "user_is_owner": user_is_owner,
            "counterparty": key,
            "source": "detection",
            "gate_source": source,
        },
    ))
    return ResponsibilityResult(
        "user" if user_is_owner else "other", confidence, reasoning, suppressed=False,
        project_label=getattr(atomic, "project_label", None),
        project_owner=getattr(atomic, "project_owner", None),
        user_is_owner=user_is_owner, source="detection",
    )


def _write_verdict_to_atomic(atomic, verdict: ResponsibilityResult, decided_by: str) -> None:
    """The verdict that decided this atomic becomes its tag, so the persist sites store it
    as Commitment.ownership (the ⓘ on the card shows what decided THIS email, never the
    counterparty's latest slot). An unanswered verdict keeps the model's own tag."""
    if verdict.user_is_owner is None and not verdict.project_label:
        return
    atomic.project_label = verdict.project_label or getattr(atomic, "project_label", None)
    atomic.project_owner = verdict.project_owner or getattr(atomic, "project_owner", None)
    if verdict.user_is_owner is not None:
        atomic.user_is_owner = verdict.user_is_owner
    atomic.ownership_confidence = verdict.confidence
    atomic.ownership_reasoning = verdict.reasoning or None
    atomic.ownership_source = verdict.source or decided_by


async def assess_atomic_ownership(
    db: Session,
    *,
    user_id,
    context: Optional[Context],
    atomic,
    triggering_message_id: Optional[str],
    triggering_message_body: str,
    triggering_message_from: str,
    triggering_message_to: str,
    triggering_message_subject: str,
    user_name: str,
    user_email: str,
    org_domains: List[str],
    capture: Optional[CaptureContext],
    triggering_message_cc: str,
    source: str,
    triggering_thread_id: Optional[str] = None,
) -> Optional[ResponsibilityResult]:
    """WOO Gate C — decide project + owner for THIS atomic and write the verdict back onto
    it (project_label / project_owner / user_is_owner / ownership_confidence /
    ownership_reasoning / ownership_source), so the persisted row carries what actually
    decided it (Commitment.ownership → the ⓘ on the card). The single wrapper every
    creation path calls BEFORE persisting. Never drops a row: whether a confident
    not-owner verdict hides it afterwards is the caller's call (_apply_ownership_gate).
    Verdict order: v2.9 tag on the atomic (or a fresh same-project slot / a user override
    for this thread), else the standalone Gate C call. None on flag off, no context (no
    cache home) or any error — fail-open."""
    if context is None or not getattr(settings, "ENABLE_WOO_OWNERSHIP_GATE", False):
        return None
    try:
        verdict: Optional[ResponsibilityResult] = None
        decided_by = "detection"
        if getattr(settings, "ENABLE_DETECTION_OWNERSHIP_TAG", False):
            verdict = record_detection_ownership_tag(
                db, user_id=user_id, context=context, atomic=atomic,
                triggering_message_id=triggering_message_id, source=source,
                triggering_thread_id=triggering_thread_id,
            )
        if verdict is None:
            decided_by = "llm"
            verdict = await assess_context_responsibility(
                db,
                user_id=user_id,
                context=context,
                triggering_message_id=triggering_message_id,
                triggering_message_body=triggering_message_body,
                triggering_message_from=triggering_message_from,
                triggering_message_to=triggering_message_to,
                triggering_message_subject=triggering_message_subject,
                user_name=user_name,
                user_email=user_email,
                org_domains=org_domains,
                capture=capture,
                triggering_message_cc=triggering_message_cc,
                commitment_description=atomic.description,
                commitment_counterparty=(
                    atomic.counterparty_email_or_domain or atomic.counterparty_name
                ),
                commitment_project_label=_atomic_project_label(atomic),
                commitment_thread_id=triggering_thread_id,
            )
        _write_verdict_to_atomic(atomic, verdict, decided_by)
        return verdict
    except Exception as e:  # noqa: BLE001
        logger.warning("ownership_assessment_failed", source=source, error=str(e))
        return None


async def assess_context_responsibility(
    db: Session,
    *,
    user_id,
    context: Context,
    triggering_message_id: Optional[str],
    triggering_message_body: str,
    triggering_message_from: str,
    triggering_message_to: str,
    triggering_message_subject: str,
    user_name: str,
    user_email: str,
    org_domains: List[str],
    capture: Optional[CaptureContext],
    triggering_message_cc: str = "",
    commitment_description: Optional[str] = None,
    commitment_counterparty: Optional[str] = None,
    commitment_project_label: Optional[str] = None,
    commitment_thread_id: Optional[str] = None,
) -> ResponsibilityResult:
    """WOO Gate A + Gate C — decide whether the Togi user is responsible for this context
    AND (v2) whether the user owns the project this specific commitment belongs to, so the
    caller can skip "waiting on others" creation for work that is someone else's.

    Two separate cache slots on Context.responsibilityAssessment, so a Gate C
    per-commitment verdict can never masquerade as the Gate A whole-context one
    (which drives suppression of ALL WOO creation on the context):
    - top-level keys = Gate A whole-context assessment (commitment_counterparty None)
    - "ownership" sub-dict keyed by counterparty = Gate C per-commitment verdicts
    Both TTL'd at WOO_RESPONSIBILITY_CACHE_DAYS. Fail-open: never suppresses on parse
    failure or weak signal. Always writes a responsibility_gate evaluation row for
    training. Caller commits.
    """
    if not settings.ENABLE_WOO_RESPONSIBILITY_GATE:
        return ResponsibilityResult("user", 1.0, "gate disabled", suppressed=False)

    now = datetime.now(timezone.utc)
    cache_counterparty = ownership_cache_key(commitment_counterparty, None)
    cached = (
        context.responsibilityAssessment
        if isinstance(context.responsibilityAssessment, dict) else {}
    )

    def _fresh(entry: dict) -> bool:
        ev = entry.get("evaluatedAt")
        if not isinstance(ev, str):
            return False
        try:
            ev_dt = datetime.fromisoformat(ev)
        except ValueError:
            return False
        if ev_dt.tzinfo is None:
            ev_dt = ev_dt.replace(tzinfo=timezone.utc)
        return now - ev_dt < timedelta(days=settings.WOO_RESPONSIBILITY_CACHE_DAYS)

    if cached:
        # User override is sticky regardless of age; also un-skips Gate C.
        if cached.get("override"):
            return _responsibility_from_cache(cached)
        if cache_counterparty is None:
            # Gate A: whole-context slot.
            if _fresh(cached):
                return _responsibility_from_cache(cached)
        else:
            # Gate C: per-counterparty slot.
            entry = (cached.get("ownership") or {}).get(cache_counterparty)
            # A user correction (override, written on a wrong-WOO dismiss) wins for
            # WOO_OWNERSHIP_OVERRIDE_TTL_DAYS — no model call for that counterparty until then.
            # A cached verdict about ANOTHER project / thread is a miss (_slot_applies).
            if isinstance(entry, dict) and (_override_active(entry) or _fresh(entry)) \
                    and _slot_applies(entry, commitment_project_label, commitment_thread_id):
                uio = entry.get("user_is_owner")
                try:
                    entry_conf = float(entry.get("confidence") or 0.0)
                except (TypeError, ValueError):
                    entry_conf = 0.0
                return ResponsibilityResult(
                    decision=cached.get("decision") or "unclear",
                    confidence=entry_conf,
                    reasoning=str(entry.get("reasoning") or ""),
                    suppressed=False,  # context suppression is Gate A's slot, not ours
                    project_label=entry.get("project_label"),
                    project_owner=entry.get("project_owner"),
                    user_is_owner=uio if isinstance(uio, bool) else None,
                    source=entry.get("source") or "llm",
                )

    profile = (
        db.query(UserResponsibilityProfile)
        .filter(UserResponsibilityProfile.userId == user_id)
        .first()
    )
    # Org-members directory scoped to parties on this message/commitment (reuses the
    # Gate-2 relevance filter). Best-effort; empty on any failure.
    org_members_block = "(none)"
    try:
        from app.models import UserOrgChart
        from app.services.detection.commitment_detector import _filter_relevant_members
        chart = db.query(UserOrgChart).filter(UserOrgChart.userId == user_id).first()
        members = (chart.members or []) if chart else []
        relevant_text = " ".join(filter(None, [
            triggering_message_from, triggering_message_to, triggering_message_cc,
            triggering_message_subject, (triggering_message_body or "")[:2500],
            commitment_description or "", commitment_counterparty or "",
        ]))
        relevant = _filter_relevant_members(members, relevant_text)
        if relevant:
            org_members_block = "\n".join(
                f"- {m.get('name') or '(unnamed)'} <{m.get('email') or '?'}> — "
                f"{m.get('title') or '?'}, {m.get('dept') or '?'}"
                + (f", reports to {m.get('managerEmail')}" if m.get('managerEmail') else "")
                for m in relevant
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("ownership_gate_orgchart_failed", error=str(e))

    prompt = RESPONSIBILITY_GATE_PROMPT.format(
        user_name=user_name,
        user_email=user_email,
        org_domains=", ".join(org_domains) if org_domains else "(none)",
        responsibility_profile=_format_responsibility_profile(profile),
        org_members_block=org_members_block,
        context_name=context.name or "(unnamed)",
        context_type=context.type.value if context.type else "(unknown)",
        context_stage=context.stage or "(unknown)",
        from_address=triggering_message_from,
        to_address=triggering_message_to,
        cc_address=triggering_message_cc or "(none)",
        subject=triggering_message_subject,
        message_body=(triggering_message_body or "")[:2500],
        commitment_description=commitment_description or "(whole-context assessment — no single commitment)",
        commitment_counterparty=commitment_counterparty or "(unknown)",
    )

    response_text: Optional[str] = None
    model_name: Optional[str] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    success = True
    error_message: Optional[str] = None
    parsed: Optional[Dict[str, Any]] = None

    try:
        # Blocking network call (+ time.sleep retry on 429) — keep it off the event
        # loop; this now runs per counterparty atomic, not once per context per week.
        response = await asyncio.to_thread(_generate, prompt)
        response_text = response.text
        model_name = response.model_name
        latency_ms = response.latency_ms
        prompt_tokens = response.prompt_tokens
        response_tokens = response.response_tokens
        parsed = _parse_responsibility_response(response_text)
    except Exception as e:  # noqa: BLE001
        success = False
        error_message = str(e)
        logger.warning("responsibility_gate_failed", error=error_message)

    invocation_id: Optional[uuid.UUID] = None
    if capture is not None:
        row = write_invocation_row(
            capture.db,
            user_id=user_id,
            call_site="counterparty_evaluator.responsibility_gate",
            prompt_version=RESPONSIBILITY_GATE_PROMPT_VERSION,
            prompt_text=prompt,
            response_text=response_text,
            model_name=model_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            response_tokens=response_tokens,
            success=success,
            error_message=error_message,
            email_processed_id=capture.email_processed_id,
        )
        if row is not None:
            invocation_id = row.id

    # Fail-open on parse failure — treat as "unclear", never suppress.
    if parsed is None:
        parsed_safe: Dict[str, Any] = {
            "decision": "unclear", "confidence": 0.0,
            "reasoning": "parse failure — fail open",
            "project_label": None, "project_owner": None, "user_is_owner": None,
        }
    else:
        parsed_safe = parsed
    decision = parsed_safe["decision"]
    confidence = parsed_safe["confidence"]
    reasoning = parsed_safe["reasoning"]

    # Cache on the context. Two slots (see docstring): a Gate C call must never
    # overwrite the Gate A whole-context decision — and vice versa. Both preserve
    # any prior override (a Restore must not be undone by a later re-evaluation).
    prior = (
        context.responsibilityAssessment
        if isinstance(context.responsibilityAssessment, dict) else {}
    )
    # Drop legacy single-slot v2 keys so a stale pre-fix verdict can't leak.
    prior = {k: v for k, v in prior.items()
             if k not in ("project_label", "project_owner", "user_is_owner", "last_counterparty")}
    if cache_counterparty is None:
        # Gate A: whole-context slot; "ownership" sub-dict carried over untouched.
        context.responsibilityAssessment = {
            **prior,
            "decision": decision,
            "confidence": confidence,
            "reasoning": reasoning,
            "evaluatedAt": now.isoformat(),
            "override": prior.get("override"),
        }
        result = _responsibility_from_cache(context.responsibilityAssessment)
    else:
        # Gate C: per-counterparty slot; Gate A top-level keys carried over untouched.
        _write_ownership_slot(
            context, cache_counterparty,
            project_label=parsed_safe["project_label"],
            project_owner=parsed_safe["project_owner"],
            user_is_owner=parsed_safe["user_is_owner"],
            confidence=confidence, reasoning=reasoning, source="llm", prior=prior,
        )
        result = ResponsibilityResult(
            decision, confidence, reasoning, suppressed=False,
            project_label=parsed_safe["project_label"],
            project_owner=parsed_safe["project_owner"],
            user_is_owner=parsed_safe["user_is_owner"],
            source="llm",
        )

    # Always log a responsibility_gate evaluation row for training data.
    db.add(CounterpartyRecordEvaluation(
        id=uuid.uuid4(),
        userId=user_id,
        commitmentId=None,
        contextId=context.id,
        triggeringMessageId=triggering_message_id,
        evaluationDecision="responsibility_gate",
        decisionConfidence=confidence,
        invocationId=invocation_id,
        payload={
            "decision": decision,
            "reasoning": reasoning,
            "parsed": parsed is not None,
            "project_label": parsed_safe["project_label"],
            "project_owner": parsed_safe["project_owner"],
            "user_is_owner": parsed_safe["user_is_owner"],
            "counterparty": cache_counterparty,
        },
    ))

    if result.suppressed:
        logger.info(
            "woo_responsibility_suppressed_context",
            context_id=str(context.id),
            confidence=confidence,
            reasoning=reasoning,
        )
    return result


def _apply_dependency_gate(
    db: Session,
    *,
    created: Commitment,
    atomic,
    user_id,
    context_id,
    triggering_message_id: Optional[str],
    source: str,
) -> bool:
    """WOO Gate B — if this counterparty atomic isn't something the user is actually
    waiting on (user_dependency is False), hide it instead of surfacing it: demote to
    low_relevance + set suppressedByGate="dependency" + log a dependency_gate eval row.
    Recoverable via the suppressed-WOO review path. Returns True if suppressed."""
    if not (settings.ENABLE_WOO_RESPONSIBILITY_GATE and getattr(atomic, "user_dependency", None) is False):
        return False
    created.relevanceTier = RelevanceTier.low_relevance.value
    created.suppressedByGate = "dependency"
    db.add(CounterpartyRecordEvaluation(
        id=uuid.uuid4(),
        userId=user_id,
        commitmentId=created.id,
        contextId=context_id,
        triggeringMessageId=triggering_message_id,
        evaluationDecision="dependency_gate",
        decisionConfidence=None,
        invocationId=None,
        payload={
            "gate": "dependency",
            "source": source,
            "description": (created.description or "")[:200],
        },
    ))
    logger.info("woo_dependency_suppressed", commitment_id=str(created.id), source=source)
    return True


async def _run_new_record_evaluation(
    db: Session,
    *,
    user_id,
    context: Context,
    triggering_message_id: Optional[str],
    triggering_message_body: str,
    triggering_message_from: str,
    triggering_message_to: str,
    triggering_message_subject: str,
    user_name: str,
    user_email: str,
    org_domains: List[str],
    capture: Optional[CaptureContext],
    coverage_gate: Optional[CoverageGateResult],
    triggering_thread_id: Optional[str] = None,
    triggering_message_cc: str = "",
) -> List[uuid.UUID]:
    """Coverage Gate said gap — run the existing detector and persist any high-confidence
    counterparty atomics it returns. Stricter thresholds enforced (high on actor AND action).
    """
    from app.models import SignalSourceType
    from app.services.detection.commitment_detector import detect_commitments
    from app.services.detection.post_processor import _persist_single_atomic

    try:
        result = await detect_commitments(
            content=triggering_message_body[:3000],
            source_type="Email",
            subject=triggering_message_subject,
            from_address=triggering_message_from,
            to_address=triggering_message_to,
            context_summary=context.name or "",
            user_name=user_name,
            user_email=user_email,
            user_role="(unknown)",
            prior_turn=None,
            existing_commitments="(see counterparty pipeline)",
            capture=capture,
            org_domains=org_domains,
            channel="inbound",
            user_identity=None,
            detect_counterparty=True,   # emit what the counterparty owes (don't suppress)
            # Best-effort: v2.6 post-filter parties — To AND Cc (a Cc'd colleague is
            # a legitimate counterparty; without Cc the filter demotes them as
            # counterparty_not_in_thread). Comma-joined strings upstream.
            recipient_emails=[
                a.strip()
                for part in (triggering_message_to or "", triggering_message_cc or "")
                for a in part.split(",")
                if a.strip()
            ],
        )
    except Exception as e:
        logger.warning("new_record_evaluation_detect_failed", error=str(e))
        return []

    if not result.commitments:
        return []

    new_ids: List[uuid.UUID] = []
    for atomic in result.commitments:
        oc = (atomic.output_class or "").lower()
        if oc != OutputClass.counterparty_commitment.value:
            continue
        # Require at least MEDIUM on actor AND action (was high+high). The detector
        # reports confidence as string tiers (high/medium/low), NOT numeric. Medium
        # WOOs — e.g. conditional promises ("I'll send X once we see the numbers") —
        # are now surfaced; only low/very_low are filtered as noise.
        conf = atomic.confidence or {}
        actor_c = str(conf.get("actor", "")).lower()
        action_c = str(conf.get("action", "")).lower()
        _ALLOWED = {"high", "medium"}
        if actor_c not in _ALLOWED or action_c not in _ALLOWED:
            logger.info("new_record_skipped_low_confidence",
                        actor=actor_c, action=action_c,
                        description=(atomic.description or "")[:80])
            continue

        # WOO Gate C — project/owner verdict for THIS atomic, written onto it before persist
        # (→ Commitment.ownership); a confident not-owner hides the row below, never skips it.
        ownership_verdict = await assess_atomic_ownership(
            db, user_id=user_id, context=context, atomic=atomic,
            triggering_message_id=triggering_message_id,
            triggering_thread_id=triggering_thread_id,
            triggering_message_body=triggering_message_body,
            triggering_message_from=triggering_message_from,
            triggering_message_to=triggering_message_to,
            triggering_message_subject=triggering_message_subject,
            user_name=user_name, user_email=user_email,
            org_domains=org_domains, capture=capture,
            triggering_message_cc=triggering_message_cc,
            source="inbound_new_record",
        )

        created = _persist_single_atomic(
            db, user_id, atomic,
            output_class=OutputClass.counterparty_commitment,
            src_type=SignalSourceType.email,
            source_id=triggering_message_id or "(unknown)",
            context=context,
            source_ref=triggering_message_subject,
            source_thread_id=triggering_thread_id,
            source_sender=triggering_message_from,
            deal_id=None,
            org_domains=org_domains,
            source_type_raw="email",
        )
        if created is not None:
            # WOO Gate B — hide WOOs the user isn't actually waiting on (recoverable).
            suppressed = _apply_dependency_gate(
                db, created=created, atomic=atomic, user_id=user_id,
                context_id=context.id, triggering_message_id=triggering_message_id,
                source="inbound_new_record",
            )
            # WOO Gate C — hide (recoverable) a WOO on a project the user confidently does
            # not own; Gate B's label wins when both fire.
            if not suppressed:
                suppressed = _apply_ownership_gate(
                    db, created=created, verdict=ownership_verdict, atomic=atomic,
                    user_id=user_id, context_id=context.id,
                    triggering_message_id=triggering_message_id,
                    source="inbound_new_record", hide=True,
                )
            if not suppressed:
                created.relevanceTier = RelevanceTier.high.value
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=created.id,
                contextId=context.id,
                userId=user_id,
                eventType=CommitmentEventType.counterparty_record_new,
                actor="system",
                payload={
                    "actor_confidence": actor_c,
                    "action_confidence": action_c,
                    "coverage_gate_reasoning": coverage_gate.reasoning if coverage_gate else None,
                    "uncovered_workstream": coverage_gate.uncovered_workstream if coverage_gate else None,
                    "suppressed_by_gate": created.suppressedByGate if suppressed else None,
                },
            ))
            # Only active (surfaced) records count as new; suppressed ones stay hidden.
            if not suppressed:
                new_ids.append(created.id)

    return new_ids


async def scan_outbound_for_delegation(
    db: Session,
    *,
    user_id,
    message_id: Optional[str],
    thread_id: Optional[str],
    subject: str,
    from_address: str,
    recipient_emails: List[str],
    body: str,
    prior_turn: Optional[str],
    user_name: str,
    user_email: str,
    org_domains: List[str],
    capture: Optional[CaptureContext],
    cc: str = "",
) -> List[uuid.UUID]:
    """Outbound Delegation (Spec 2 extension): from the user's OWN sent message, detect
    work the user delegates/requests of others ("looping in Sales & Marketing", "@team
    please review", "contact X directly") and create counterparty "waiting on others"
    records. Mirrors _run_new_record_evaluation but framed for the user's outbound
    delegation; no Coverage Gate (the user explicitly stated the hand-off). Records are
    written status=detected and surface in § Waiting On Others once the user has
    completed their part of the thread. Ships behind ENABLE_OUTBOUND_DELEGATION (dark
    until the labeled eval passes). Caller commits; never raises.
    """
    if not settings.ENABLE_OUTBOUND_DELEGATION:
        return []
    from app.models import SignalSourceType
    from app.services.detection.commitment_detector import detect_commitments
    from app.services.detection.post_processor import (
        _persist_single_atomic,
        _resolve_or_create_context_for_counterparty,
    )
    from app.services.detection.quote_stripper import strip_quoted_lines

    # Analyse ONLY what the user wrote in THIS reply. The raw sent body has the quoted
    # thread appended below it; without stripping, the detector re-reads the counterparty's
    # quoted promises ("I'll set up access by Friday", "we'd like to countersign") and
    # emits them as bogus delegation WOOs attributed to the user's reply.
    new_text = strip_quoted_lines(body)
    if not new_text or not new_text.strip():
        return []

    try:
        result = await detect_commitments(
            content=new_text[:3000],
            source_type="Email",
            subject=subject,
            from_address=from_address,
            to_address=", ".join(recipient_emails),
            context_summary="",
            user_name=user_name,
            user_email=user_email,
            user_role="(unknown)",
            prior_turn=prior_turn,
            existing_commitments="(see counterparty pipeline)",
            capture=capture,
            org_domains=org_domains,
            channel="outbound",
            user_identity=None,
            detect_outbound_delegation=True,
            recipient_emails=recipient_emails,  # v2.6 post-filter parties
        )
    except Exception as e:
        logger.warning("outbound_delegation_detect_failed", error=str(e))
        return []

    new_ids: List[uuid.UUID] = []
    for atomic in result.commitments or []:
        if (atomic.output_class or "").lower() != OutputClass.counterparty_commitment.value:
            continue
        # Require at least MEDIUM on actor AND action — same bar as the inbound
        # new-record pass; filters vague "someone should look at this" noise.
        conf = atomic.confidence or {}
        actor_c = str(conf.get("actor", "")).lower()
        action_c = str(conf.get("action", "")).lower()
        _ALLOWED = {"high", "medium"}
        if actor_c not in _ALLOWED or action_c not in _ALLOWED:
            logger.info("outbound_delegation_skipped_low_confidence",
                        actor=actor_c, action=action_c,
                        description=(atomic.description or "")[:80])
            continue
        # Attach a Context so this WOO surfaces on the MAIN dashboard — its
        # Waiting-on-Others query filters primaryContextId != NULL, so a context-less
        # outbound-delegation WOO would show only in the per-thread extension sidebar.
        # Mirrors the inbound holding-bucket path: resolves/creates one open Context per
        # (user, counterparty). Returns None for unnamed internal teams ("__internal__"),
        # which then stay sidebar-only as before — harmless.
        effective_context = _resolve_or_create_context_for_counterparty(
            db, user_id, atomic, message_id or "(unknown)",
        )
        # WOO Gate C — project/owner verdict for THIS ask, written onto the atomic before
        # persist (→ Commitment.ownership, the ⓘ on the card). Enforced below exactly like
        # inbound (founders' rule, Sep 22 2026: owner ≠ user → no WOO, own asks included).
        ownership_verdict = await assess_atomic_ownership(
            db, user_id=user_id, context=effective_context, atomic=atomic,
            triggering_message_id=message_id, triggering_thread_id=thread_id,
            triggering_message_body=new_text,
            triggering_message_from=from_address,
            triggering_message_to=", ".join(recipient_emails),
            triggering_message_subject=subject,
            user_name=user_name, user_email=user_email,
            org_domains=org_domains, capture=capture,
            triggering_message_cc=cc,
            source="outbound_delegation",
        )
        created = _persist_single_atomic(
            db, user_id, atomic,
            output_class=OutputClass.counterparty_commitment,
            src_type=SignalSourceType.email,
            source_id=message_id or "(unknown)",
            context=effective_context,
            source_ref=subject,
            source_thread_id=thread_id,
            # The user's own address, normalised to a bare lowercase email (the Gmail From
            # header can be "Name <addr>"): the sidebar shows outbound-delegation WOOs without
            # the thread_has_completed gate by matching sourceSender against the user's
            # addresses (primary + aliases). Any future outbound-authored creation path must
            # pass the user's address here the same way.
            source_sender=extract_email_address(from_address),
            deal_id=None,
            org_domains=org_domains,
            source_type_raw="email",
        )
        if created is not None:
            # WOO Gate B — hide delegations the user isn't actually waiting on (recoverable).
            suppressed = _apply_dependency_gate(
                db, created=created, atomic=atomic, user_id=user_id,
                context_id=created.primaryContextId, triggering_message_id=message_id,
                source="outbound_delegation",
            )
            # WOO Gate C — hide (recoverable) when the user confidently does NOT own the
            # project, own ask or not. Gate B's label wins when both fire.
            if not suppressed:
                suppressed = _apply_ownership_gate(
                    db, created=created, verdict=ownership_verdict, atomic=atomic,
                    user_id=user_id, context_id=created.primaryContextId,
                    triggering_message_id=message_id, source="outbound_delegation", hide=True,
                )
            if not suppressed:
                created.relevanceTier = RelevanceTier.high.value
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=created.id,
                userId=user_id,
                eventType=CommitmentEventType.counterparty_record_new,
                actor="system",
                payload={
                    "actor_confidence": actor_c,
                    "action_confidence": action_c,
                    "source": "outbound_delegation",
                    "suppressed_by_gate": created.suppressedByGate if suppressed else None,
                },
            ))
            if not suppressed:
                new_ids.append(created.id)

    if new_ids:
        logger.info("outbound_delegation_records_created",
                    count=len(new_ids), message_id=message_id)
    return new_ids
