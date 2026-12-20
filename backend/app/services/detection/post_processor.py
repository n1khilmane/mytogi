"""Post-processor for detected commitments.

Runs after the LLM commitment detector. Responsibilities:

v2.1 (always on):
- Deduplication against existing commitments
- Context auto-assignment (email thread -> deal -> Context)
- Commitment record + "detected" event creation

v2.2 (gated by settings.ENABLE_COMPOSITION_V22):
- Constraint attachment: constraint atomics are NOT written as standalone rows;
  they attach as metadata on the atomic they reference. Orphan constraints
  (no related atomic) are discarded with a logged warning.
- Routing by output_class: user_commitment -> Composition Layer -> Commitment;
  context_event / deferred_intent -> Commitment row stamped with output_class
  (holding bucket, not surfaced in the dashboard UI);
  counterparty_commitment -> dropped with defensive log (the v2.2 prompt
  already suppresses these; any that slip through are belt-and-braces logged).
- Invalid output_class -> drop atomic, log classifier_invalid_output_class event.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import structlog
from sqlalchemy import and_, or_
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CommitmentDirection,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentExplicitness,
    CommitmentStatus,
    CommitmentType,
    CompositionOrigin,
    Context,
    ContextActiveState,
    ContextType,
    CounterpartyKind,
    OutputClass,
    SignalSourceType,
)
from app.services.detection.commitment_detector import TYPE_TO_OUTPUT_CLASS, DetectedCommitment
from app.services.detection.ownership_cache import ownership_tag_for_atomic

logger = structlog.get_logger()


# Meeting-attendance suppression (Maya/mpg + Jordan/calendar-invite). Matches an
# atomic whose action is JUST "attend/join a meeting/call" — calendar attendance, not
# a tracked deliverable. Applies to BOTH sides: a counterparty "waiting on {X} to
# attend a meeting" AND a user_commitment "Attend meeting with {X}" — the noise a
# Google Calendar invite produces. Per product rule, a meeting invite should only
# yield a commitment when the counterparty requests real prep work; prep verbs
# (prepare/send/review/draft…) are NOT attendance verbs, so they don't match here and
# survive. Tight by design: an attendance verb followed (within a short span) by a
# meeting-type noun. Gated by ENABLE_MEETING_ATTENDANCE_SUPPRESSION.
_MEETING_ATTENDANCE_RE = re.compile(
    r"\b(?:attend(?:s|ing|ed)?|join(?:s|ing|ed)?|be\s+present|be\s+available|"
    r"show\s+up|rsvp|confirm(?:s|ing|ed)?\s+(?:their\s+|his\s+|her\s+|your\s+)?attendance)\b"
    # Span 60 (was 40): "Attend the SI Global Dashboard Progress Review meeting"
    # put 41 chars between verb and noun and leaked to prod (Sep 2026).
    r"[^.!?\n]{0,60}?"
    r"\b(?:meeting|call|demo|session|webinar|sync|stand[-\s]?up|kick[-\s]?off|"
    r"conference|appointment|catch[-\s]?up|one[-\s]?on[-\s]?one|1[-\s]?on[-\s]?1|"
    r"interview|workshop|standup|review|retro(?:spective)?|coffee\s+break|lunch|"
    r"town\s?hall|all[-\s]?hands|check[-\s]?in|huddle|1:1)\b",
    re.IGNORECASE,
)


# A deliverable verb AFTER the attendance phrase means the atomic mixes attendance
# with real work ("attend the pricing review AND PRESENT the updated proposal") —
# only PURE attendance is noise. "review" and "demo" are deliberately absent: both
# double as meeting nouns ("join the call to review pricing", "attend demo on
# Friday" are attendance noise per the original product rule).
_DELIVERABLE_TAIL_RE = re.compile(
    # (?<!be )present: the VERB, not the adjective in "be present for the 1-on-1".
    r"\b(?:(?<!be )present|send|prepare|draft|share|submit|write|deliver|provide|"
    r"finalize|circulate|create)\b",
    re.IGNORECASE,
)


def _is_meeting_attendance(atomic: DetectedCommitment) -> bool:
    """True when an atomic's action is MERELY attending/joining a meeting/call — either
    a counterparty 'waiting on {X} to attend …' or a user_commitment 'Attend meeting
    with {X}'. Checks the atomic's own summary (title + description), NOT the raw source
    excerpt, so a quoted meeting mention on an unrelated deliverable won't trip it.
    Prep-work deliverables ('prepare/send/review … for the meeting') use non-attendance
    verbs and return False, so a meeting invite that requests prep still yields a task.
    An attendance phrase FOLLOWED by a deliverable verb also returns False — the
    suppression must never eat a real commitment that happens to mention attending."""
    text = f"{atomic.title or ''} {atomic.description or ''}"
    m = _MEETING_ATTENDANCE_RE.search(text)
    if not m:
        return False
    return not _DELIVERABLE_TAIL_RE.search(text[m.end():])


def _map_source_type(source_type_str: str) -> SignalSourceType:
    """Map source type string to enum."""
    mapping = {
        "email": SignalSourceType.email,
        "meeting": SignalSourceType.meeting,
    }
    return mapping.get(source_type_str.lower(), SignalSourceType.manual)


def _seed_ownership_from_user_atomic(
    db: Session,
    user_id,
    atomic: DetectedCommitment,
    source_id: str,
    source_sender: Optional[str],
) -> None:
    """Detection v2.9 — a USER commitment on an inbound email carries the ownership tag the
    main detector answered with the whole email in view. Write it to the per-counterparty
    ownership cache now, so when the user later replies ("go ahead") the outbound WOO gate
    finds a warm, well-informed slot instead of guessing from the quote-stripped reply.
    Side effect only: never blocks or alters the user's own commitment. RESOLVE-ONLY: it
    never creates a Context just to hold a tag (colleague senders stay out of the context
    table on purpose). Fail-open: no context / no key → nothing written; Gate C falls back
    to its own LLM call later."""
    if not getattr(settings, "ENABLE_DETECTION_OWNERSHIP_TAG", False):
        return
    if getattr(atomic, "user_is_owner", None) is None:
        return
    try:
        keyed = atomic
        ctx = _resolve_or_create_context_for_counterparty(db, user_id, atomic, source_id, create=False)
        if ctx is None and source_sender and "@" in source_sender:
            # Colleague asks are often tagged __internal__ → key the slot by the SENDER,
            # which is what the outbound-delegation path resolves for a reply to them.
            import re
            from dataclasses import replace as _dc_replace
            m = re.search(r"[\w.+-]+@[\w.-]+", source_sender)
            if m:
                keyed = _dc_replace(
                    atomic, counterparty_email_or_domain=m.group(0).lower(), counterparty_name=None,
                )
                ctx = _resolve_or_create_context_for_counterparty(db, user_id, keyed, source_id, create=False)
        if ctx is None:
            return
        from app.services.detection.counterparty_evaluator import record_detection_ownership_tag
        record_detection_ownership_tag(
            db, user_id=user_id, context=ctx, atomic=keyed,
            triggering_message_id=source_id, source="user_commitment_inbound",
        )
    except Exception as e:  # noqa: BLE001 — seeding is best-effort
        logger.warning("ownership_seed_failed", source_id=source_id, error=str(e))


def _resolve_or_create_context_for_counterparty(
    db: Session,
    user_id,
    atomic: DetectedCommitment,
    source_id: str,
    create: bool = True,
) -> Optional[Context]:
    """Find or auto-create a Context for a counterparty commitment when no
    HubSpot-linked context exists.

    Scope: one open Context per (user, counterparty_email_or_domain).

    Guards (limit context explosion):
      - skip if counterpartyEmailOrDomain is missing or sentinel "__internal__"
      - skip if counterpartyKind is internal/sentinel (only external get contexts)
      - skip if actor confidence is below medium (avoid noise)

    Returns the resolved/created Context, or None if guards skipped.
    """
    cp_key = (atomic.counterparty_email_or_domain or "").strip().lower()
    if not cp_key or cp_key == "__internal__":
        return None

    # Classify counterparty kind here too — caller hasn't done it yet. We don't
    # have org_domains in scope; rely on the atomic's parsed shape. The actual
    # classification happens later in _persist_single_atomic via _classify_counterparty_kind,
    # but for the auto-create guard, the simplest signal is: if counterparty looks
    # like an explicit external person (has @ or a domain that's not __internal__),
    # treat as external candidate.
    # Note: the stricter check happens via the kind written to the Commitment row;
    # if it turns out internal, we'll already have linked to the auto-context, but
    # that's harmless — internal commitments on auto-contexts are still valid.

    # Actor-confidence guard: skip on low confidence to avoid spawning contexts from noise.
    # confidence dict uses string labels ("high"/"medium"/"low"/"very_low") in this codebase.
    actor_conf_label = "low"
    if atomic.confidence:
        actor_conf_label = str(atomic.confidence.get("actor", "low") or "low").lower()
    if actor_conf_label not in ("high", "medium"):
        return None

    # Lookup: reuse ANY active/dormant context that has a commitment for this
    # counterparty, regardless of that commitment's status (B fix). The previous
    # detected/pending-only filter meant a fresh email — or one arriving after the
    # counterparty's prior commitments completed/dismissed (or after a rolled-back
    # crash left an orphan) — found nothing and spawned a DUPLICATE context. Order
    # by oldest so we converge on the original/canonical context (one per deal/counterparty).
    existing = db.query(Context).filter(
        and_(
            Context.userId == user_id,
            Context.activeState.in_([
                ContextActiveState.active.value,
                ContextActiveState.dormant.value,
            ]),
        )
    ).join(
        Commitment, Commitment.primaryContextId == Context.id
    ).filter(
        Commitment.outputClass == OutputClass.counterparty_commitment,
        sa_func.lower(Commitment.counterpartyEmailOrDomain) == cp_key,
    ).order_by(Context.createdAt.asc()).first()
    if existing is not None:
        return existing
    if not create:
        return None  # resolve-only callers (v2.9 ownership seeding) never mint contexts

    # Create a fresh auto-context.
    new_ctx = Context(
        id=uuid.uuid4(),
        userId=user_id,
        type=ContextType.deal,
        name=(atomic.counterparty_name or atomic.counterparty_email_or_domain or "Counterparty")[:200],
        activeState=ContextActiveState.active.value,
        activeStateChangedAt=datetime.now(timezone.utc),
        autoCreated=True,
    )
    db.add(new_ctx)
    db.flush()
    db.add(CommitmentEventLog(
        id=uuid.uuid4(),
        commitmentId=None,
        contextId=new_ctx.id,
        userId=user_id,
        eventType=CommitmentEventType.context_state_changed,
        actor="system",
        payload={
            "reason": "auto_created_for_counterparty",
            "counterparty": cp_key,
            "counterparty_name": atomic.counterparty_name,
            "source_id": source_id,
            "actor_confidence": actor_conf_label,
        },
    ))
    logger.info(
        "context_auto_created_for_counterparty",
        user_id=str(user_id),
        context_id=str(new_ctx.id),
        counterparty=cp_key,
    )
    return new_ctx


def _is_duplicate(
    db: Session,
    user_id,
    source_type: SignalSourceType,
    source_id: str,
    description: str,
) -> bool:
    """Check if a commitment with same source and description already exists."""
    existing = db.query(Commitment).filter(
        and_(
            Commitment.userId == user_id,
            Commitment.sourceType == source_type,
            Commitment.sourceId == source_id,
            Commitment.description == description,
            # Only ACTIVE (detected/pending) or completed rows block re-creation.
            # Dismissed/expired rows must NOT — otherwise a manual redetect (which
            # soft-dismisses the old row then re-scans) can never re-create the
            # commitment, leaving the thread permanently empty (expiryReason=manual_redetect).
            Commitment.dismissedAt.is_(None),
            Commitment.expiredAt.is_(None),
        )
    ).first()
    return existing is not None


def _is_thread_duplicate(
    db: Session,
    user_id,
    source_thread_id: str,
    description: str,
) -> bool:
    """True when a user_commitment with the same normalized description already exists
    anywhere on this THREAD — open or USER-dismissed. A dismissal is an answer: the
    next "Re:" in the thread must not resurrect the same card (Sep 2026 prod:
    identical 'Respond to Maya on Natalia's return' suggested and dismissed twice).
    Two carve-outs so legitimate repeats still persist:
      - COMPLETED rows do not block — a recurring thread re-asking the same thing
        ("send the updated deck", weekly) is a genuinely new instance once the last
        one was done.
      - Rows expired by manual redetect (expiryReason='manual_redetect') do not
        block, so redetect can rebuild the thread."""
    desc = (description or "").strip().lower()
    if not desc:
        return False
    existing = db.query(Commitment).filter(
        and_(
            Commitment.userId == user_id,
            Commitment.sourceThreadId == source_thread_id,
            Commitment.outputClass == OutputClass.user_commitment,
            sa_func.lower(Commitment.description) == desc,
            Commitment.status != CommitmentStatus.completed,
            or_(
                Commitment.expiryReason.is_(None),
                Commitment.expiryReason != "manual_redetect",
            ),
        )
    ).first()
    return existing is not None


def _find_open_counterparty_row(
    db: Session,
    user_id,
    src_type: SignalSourceType,
    source_id: str,
    atomic: DetectedCommitment,
) -> Optional[Commitment]:
    """Return an existing OPEN counterparty_commitment row from the SAME email for the
    SAME counterparty, or None. "Open" = not dismissed and not expired (detected/pending/
    completed all block a fresh row, matching _is_duplicate's philosophy).

    Counterparty match key: email/domain if the atomic carries one, else the name.
    Case-insensitive. Returns None when the atomic has neither key (can't scope safely).
    """
    email = (atomic.counterparty_email_or_domain or "").strip().lower()
    name = (atomic.counterparty_name or "").strip().lower()
    if not email and not name:
        return None

    q = db.query(Commitment).filter(
        Commitment.userId == user_id,
        Commitment.sourceType == src_type,
        Commitment.sourceId == source_id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.dismissedAt.is_(None),
        Commitment.expiredAt.is_(None),
    )
    if email:
        q = q.filter(sa_func.lower(Commitment.counterpartyEmailOrDomain) == email)
    else:
        q = q.filter(sa_func.lower(Commitment.counterpartyName) == name)
    return q.order_by(Commitment.createdAt.asc()).first()


def _fold_atomic_into(existing: Commitment, atomic: DetectedCommitment) -> None:
    """Record a skipped duplicate counterparty atomic on the kept row so no signal is
    lost. Stored under compositionMetadata.folded_atomics (does NOT touch atomicRecord,
    so the Split feature is unaffected). Reassigns the JSONB attr so SQLAlchemy flags it
    dirty."""
    meta = dict(existing.compositionMetadata or {})
    folded = list(meta.get("folded_atomics", []))
    folded.append({
        "description": atomic.description,
        "source_text": atomic.source_text,
        "confidence": atomic.confidence,
        "title": atomic.title,
    })
    meta["folded_atomics"] = folded
    existing.compositionMetadata = meta


def _classify_counterparty_kind(
    counterparty_email_or_domain: Optional[str],
    org_domains: List[str],
) -> Optional[CounterpartyKind]:
    """Classify a counterparty as internal vs external vs sentinel.

    - Sentinel: explicit "__internal__" value from classifier for internal-only work
      with no specific external party (spec §3.2).
    - Internal: counterparty domain matches one of the user's org_domains.
    - External: otherwise.
    """
    if not counterparty_email_or_domain:
        return None
    val = counterparty_email_or_domain.strip().lower()
    if val == "__internal__":
        return CounterpartyKind.sentinel
    # Extract the domain portion if the value is an email
    domain = val.rsplit("@", 1)[-1] if "@" in val else val
    org_set = {d.lower() for d in org_domains}
    return CounterpartyKind.internal if domain in org_set else CounterpartyKind.external


def attach_constraints(
    detected: List[DetectedCommitment],
    db: Session,
    user_id,
    source_id: str,
) -> List[DetectedCommitment]:
    """v2.2: Pull constraint atomics out of the detected list and attach them as
    metadata flags on the atomic they reference. Orphans (relates_to_atomic_index
    is None, out of range, or points at another constraint) are discarded with a
    logged warning + constraint_orphan_discarded event.

    Returns the detected list with constraints removed (and their content folded
    into target atomics' flags / constraint_text metadata).
    """
    # Build an index map from atomic_index -> position in the current list so
    # we can resolve references after the list has been filtered.
    by_atomic_index: Dict[int, int] = {}
    for pos, atomic in enumerate(detected):
        if atomic.atomic_index is not None:
            by_atomic_index[atomic.atomic_index] = pos

    survivors: List[DetectedCommitment] = []
    for atomic in detected:
        if atomic.type != "constraint":
            survivors.append(atomic)
            continue

        rti = atomic.relates_to_atomic_index
        target_pos = by_atomic_index.get(rti) if rti is not None else None
        target = detected[target_pos] if target_pos is not None else None

        if target is None or target.type == "constraint":
            # Orphan — discard and log
            logger.warning(
                "constraint_orphan_discarded",
                source_id=source_id,
                description=atomic.description[:120],
                relates_to_atomic_index=rti,
            )
            try:
                db.add(CommitmentEventLog(
                    id=uuid.uuid4(),
                    commitmentId=None,
                    userId=user_id,
                    eventType=CommitmentEventType.constraint_orphan_discarded,
                    actor="system",
                    payload={
                        "source_id": source_id,
                        "description": atomic.description,
                        "source_text": atomic.source_text,
                        "relates_to_atomic_index": rti,
                    },
                ))
            except Exception as exc:
                # Don't let a stray event-write failure block the detection write.
                logger.warning("constraint_orphan_log_failed", error=str(exc))
            continue

        # Attach the constraint as metadata on the target atomic.
        target.flags = list(target.flags) + ["has_constraint"]
        # Stash the raw constraint text where Layer 3 will fold it into commitment metadata.
        # We use a private attribute to avoid changing the dataclass shape.
        constraints: List[Dict[str, Any]] = getattr(target, "_attached_constraints", [])
        constraints.append({
            "description": atomic.description,
            "source_text": atomic.source_text,
        })
        setattr(target, "_attached_constraints", constraints)

    return survivors


def _build_metadata_payload(atomic: DetectedCommitment) -> Optional[Dict[str, Any]]:
    """Return a metadata dict (suitable for compositionMetadata JSONB) capturing
    any attached constraints + raw counterparty/context fields preserved for
    diagnostics. Returns None if there is nothing to record."""
    constraints = getattr(atomic, "_attached_constraints", None)
    if not constraints and not atomic.counterparty_name and not atomic.context_label:
        return None
    payload: Dict[str, Any] = {}
    if constraints:
        payload["attached_constraints"] = constraints
    if atomic.counterparty_name:
        payload["counterparty_name"] = atomic.counterparty_name
    if atomic.context_label:
        payload["context_label"] = atomic.context_label
    return payload or None


def _persist_single_atomic(
    db: Session,
    user_id,
    atomic: DetectedCommitment,
    output_class: OutputClass,
    src_type: SignalSourceType,
    source_id: str,
    context: Optional[Context],
    source_ref: Optional[str],
    source_thread_id: Optional[str],
    source_sender: Optional[str],
    deal_id: Optional[str],
    org_domains: List[str],
    source_type_raw: str,
) -> Optional[Commitment]:
    """Persist one atomic as a single-atomic Commitment row. Mirrors v2.1 behavior
    with v2.2 fields populated. Returns the created Commitment, or None on dedup."""
    if _is_duplicate(db, user_id, src_type, source_id, atomic.description):
        logger.debug("Duplicate commitment skipped", description=atomic.description[:50], source_id=source_id)
        return None

    # Thread-level user_commitment dedup (v2.7): successive replies on one thread
    # re-emitting the same ask must not create a second identical card — including
    # after the user dismissed the first one.
    if (
        output_class == OutputClass.user_commitment
        and source_thread_id
        and _is_thread_duplicate(db, user_id, source_thread_id, atomic.description)
    ):
        logger.info(
            "thread_dedup_skipped",
            source_id=source_id,
            thread_id=source_thread_id,
            description=(atomic.description or "")[:80],
        )
        return None

    # Meeting-attendance suppression (Maya/mpg + Jordan/calendar-invite): drop an
    # atomic whose action is merely "attend/join a meeting/call" — calendar attendance
    # is not a tracked deliverable. Covers BOTH a counterparty "waiting on {X} to
    # attend …" AND a user_commitment "Attend meeting with {X}" (the Google Calendar
    # invite case). Hard-drop; log every hit for prod sanity-checking. NOTE: in the
    # v2.2 path user_commitment attendance is filtered pre-composition (see
    # process_detected_commitments); this catches the v2.1 + single-atomic paths.
    if (
        output_class in (OutputClass.counterparty_commitment, OutputClass.user_commitment)
        and settings.ENABLE_MEETING_ATTENDANCE_SUPPRESSION
        and _is_meeting_attendance(atomic)
    ):
        logger.info(
            "meeting_attendance_suppressed",
            output_class=output_class.value,
            source_id=source_id,
            counterparty=atomic.counterparty_name or atomic.counterparty_email_or_domain,
            description=(atomic.description or "")[:120],
        )
        return None

    # Counterparty email-level dedup (Maya/mpg): one email must not spawn multiple
    # near-duplicate "waiting on {counterparty}" rows. If an open counterparty row from
    # THIS email for THIS counterparty already exists, fold this atomic into it and skip.
    # Runs on all 3 counterparty paths (all funnel through here). The session has
    # autoflush=False, so flush explicitly or an earlier insert in the same batch is
    # invisible to this query.
    if (
        output_class == OutputClass.counterparty_commitment
        and settings.ENABLE_COUNTERPARTY_EMAIL_DEDUP
    ):
        db.flush()
        existing = _find_open_counterparty_row(db, user_id, src_type, source_id, atomic)
        if existing is not None:
            _fold_atomic_into(existing, atomic)
            logger.info(
                "counterparty_email_dedup_skipped",
                source_id=source_id,
                kept_commitment_id=str(existing.id),
                counterparty=atomic.counterparty_name or atomic.counterparty_email_or_domain,
                skipped_description=(atomic.description or "")[:80],
            )
            return None

    try:
        commitment_type = CommitmentType(atomic.type)
    except ValueError:
        commitment_type = CommitmentType.standard

    try:
        direction = CommitmentDirection(atomic.direction)
    except ValueError:
        direction = CommitmentDirection.made

    try:
        explicitness = CommitmentExplicitness(atomic.explicit_or_implicit)
    except ValueError:
        explicitness = CommitmentExplicitness.explicit

    cp_kind = _classify_counterparty_kind(atomic.counterparty_email_or_domain, org_domains)
    metadata = _build_metadata_payload(atomic)

    # v2.4: fold is_vague into the flags list so completion classifier can read it
    # alongside the existing detection flags without a schema change.
    persisted_flags = list(atomic.flags) if atomic.flags else []
    if atomic.is_vague and "is_vague" not in persisted_flags:
        persisted_flags.append("is_vague")

    commitment = Commitment(
        id=uuid.uuid4(),
        userId=user_id,
        primaryContextId=context.id if context else None,
        type=commitment_type,
        direction=direction,
        explicitOrImplicit=explicitness,
        description=atomic.description,
        sourceText=atomic.source_text,
        detectionReasoning=getattr(atomic, "why", None),
        flags=persisted_flags if persisted_flags else None,
        confidence=atomic.confidence if atomic.confidence else None,
        status=CommitmentStatus.detected,
        sourceType=src_type,
        sourceId=source_id,
        title=atomic.title or atomic.description[:80],
        estimatedMinutes=atomic.estimated_minutes if atomic.estimated_minutes else 15,
        sourceRef=source_ref,
        sourceThreadId=source_thread_id,
        sourceSender=source_sender,
        dealId=deal_id,
        # v2.2 fields
        outputClass=output_class,
        compositionOrigin=CompositionOrigin.single_atomic,
        counterpartyName=atomic.counterparty_name,
        counterpartyEmailOrDomain=atomic.counterparty_email_or_domain,
        counterpartyKind=cp_kind,
        compositionMetadata=metadata,
        # Project/owner decided for THIS email (v2.9 tag, overwritten by the Gate C verdict
        # in assess_atomic_ownership before we get here). The ⓘ reads this, never the
        # counterparty's cache slot. None = not assessed.
        ownership=ownership_tag_for_atomic(atomic),
        # Persist the LLM-derived explicit deadline so it flows through
        # to_display_response().suggestedDueDate -> Task.dueDate (the calendar icon).
        # Composed rows already do this in composition_layer; the single-atomic
        # passthrough previously dropped action_deadline_iso, leaving dueDate blank.
        deadlines={"explicit_deadline": atomic.action_deadline_iso} if atomic.action_deadline_iso else None,
    )
    db.add(commitment)
    # Flush now. The event log below and the Gate B/C eval rows the callers add next
    # carry commitmentId FKs but no relationship() to order them after this row; with a
    # responsibility_gate eval row already pending (assess_atomic_ownership caches a fresh
    # tag before persist) SQLAlchemy inserted the evaluations table first and Postgres
    # raised counterparty_record_evaluations_commitmentId_fkey — prod, Sep 22 2026, on
    # every 30 s scan of one sent mail for 12 h (1437 billed Gemini calls).
    db.flush()

    db.add(CommitmentEventLog(
        id=uuid.uuid4(),
        commitmentId=commitment.id,
        contextId=context.id if context else None,
        userId=user_id,
        eventType=CommitmentEventType.detected,
        actor="system",
        payload={
            "source_type": source_type_raw,
            "source_id": source_id,
            "type": atomic.type,
            "direction": atomic.direction,
            "confidence": atomic.confidence,
            "flags": atomic.flags,
            "output_class": output_class.value,
        },
    ))

    if context:
        db.add(CommitmentEventLog(
            id=uuid.uuid4(),
            commitmentId=commitment.id,
            contextId=context.id,
            userId=user_id,
            eventType=CommitmentEventType.contextualized,
            actor="system",
            payload={
                "context_id": str(context.id),
                "context_name": context.name,
                "method": "auto_deal_link",
            },
        ))

    return commitment


async def process_detected_commitments(
    db: Session,
    user_id,
    detected: List[DetectedCommitment],
    source_type: str,
    source_id: str,
    deal_id: Optional[str] = None,
    source_ref: Optional[str] = None,
    source_thread_id: Optional[str] = None,
    source_sender: Optional[str] = None,
    org_domains: Optional[List[str]] = None,
    source_message_id: Optional[str] = None,
    # Gate C (project-ownership) inputs — optional; when omitted the gate judges from
    # the atomic's own source_text and fails open on weak signal.
    triggering_message_body: Optional[str] = None,
    triggering_message_to: str = "",
    triggering_message_cc: str = "",
    user_name: Optional[str] = None,
    user_email: Optional[str] = None,
) -> List[Commitment]:
    """Process detected commitments: dedup, assign context, route, persist.

    v2.2 routing (when settings.ENABLE_COMPOSITION_V22 is True):
      1. Attach constraints to their target atomics (orphans discarded).
      2. Bucket atomics by output_class.
      3. user_commitment -> Composition Layer (groups + synthesizes description) -> Commitment rows.
      4. context_event / deferred_intent -> Commitment row stamped with that output_class.
      5. counterparty_commitment / invalid output_class -> dropped + logged.

    When the flag is off, every atomic is written as a single-atomic Commitment
    with output_class set to whatever the classifier emitted (or the
    type-fallback table). Behavior matches v2.1 for the dashboard caller.

    Args:
        org_domains: User's org domains for internal/external counterparty
            classification. Falls back to [user's domain] if omitted by caller.
        source_message_id: Gmail messageId / Slack threadId — used by the
            Composition Layer for R1 (same source) and for composition_metadata.
    """
    src_type = _map_source_type(source_type)
    org_domains = org_domains or []
    created_commitments: List[Commitment] = []

    # Legacy deal-bridge lookup removed — Context.legacyDealContextId was never
    # populated, so this was always None.
    context = None

    if not settings.ENABLE_COMPOSITION_V22:
        # === v2.1 path (preserved verbatim except for stamping v2.2 fields with safe defaults) ===
        for atomic in detected:
            created = _persist_single_atomic(
                db, user_id, atomic,
                output_class=OutputClass(TYPE_TO_OUTPUT_CLASS.get(atomic.type, OutputClass.user_commitment.value)),
                src_type=src_type, source_id=source_id,
                context=context, source_ref=source_ref,
                source_thread_id=source_thread_id, source_sender=source_sender,
                deal_id=deal_id, org_domains=org_domains, source_type_raw=source_type,
            )
            if created is not None:
                created_commitments.append(created)

        if created_commitments:
            logger.info("Commitments persisted (v2.1 path)", count=len(created_commitments),
                        source_type=source_type, source_id=source_id)
        return created_commitments

    # === v2.2 path ===
    # 1. Attach constraints (drops constraint atomics; folds them as metadata).
    survivors = attach_constraints(detected, db, user_id, source_id)

    # 2. Bucket by output_class. Defensive: trust the validator's normalized value,
    # but classify against the canonical enum here to catch any drift.
    user_commitments: List[DetectedCommitment] = []
    holding_atomics: List[Tuple[OutputClass, DetectedCommitment]] = []

    for atomic in survivors:
        try:
            oc = OutputClass(atomic.output_class)
        except ValueError:
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=None,
                userId=user_id,
                eventType=CommitmentEventType.classifier_invalid_output_class,
                actor="system",
                payload={
                    "source_id": source_id,
                    "raw_output_class": atomic.output_class,
                    "type": atomic.type,
                    "description": atomic.description[:200],
                    "source_text": atomic.source_text[:200] if atomic.source_text else None,
                },
            ))
            logger.warning("classifier_invalid_output_class",
                           source_id=source_id, raw=atomic.output_class, description=atomic.description[:80])
            continue

        if oc == OutputClass.user_commitment:
            # Meeting-attendance suppression (Jordan/calendar-invite): a user_commitment
            # that's merely "Attend meeting with {X}" is calendar noise, not a tracked
            # deliverable — drop it BEFORE the Composition Layer so a bare invite yields
            # no commitment. Prep-work atomics use non-attendance verbs and survive, so
            # an invite that requests prep still produces a task.
            if (
                settings.ENABLE_MEETING_ATTENDANCE_SUPPRESSION
                and _is_meeting_attendance(atomic)
            ):
                logger.info(
                    "user_meeting_attendance_suppressed",
                    source_id=source_id,
                    description=(atomic.description or atomic.title or "")[:120],
                )
                continue
            user_commitments.append(atomic)
            _seed_ownership_from_user_atomic(db, user_id, atomic, source_id, source_sender)
        elif oc == OutputClass.counterparty_commitment:
            # Spec A — persist counterparty atomics so the per-record evaluator and
            # Coverage Gate can pick them up downstream.
            holding_atomics.append((oc, atomic))
            continue
        else:
            # context_event or deferred_intent -> holding bucket (same table)
            holding_atomics.append((oc, atomic))

    # 3. user_commitment -> Composition Layer.
    # Import locally to avoid a circular import at module load. composition_layer
    # is implemented in Step 4; if not yet available, fall through to passthrough.
    if user_commitments:
        try:
            from app.services.detection.composition_layer import compose_and_persist
            composed_rows = compose_and_persist(
                db=db,
                user_id=user_id,
                atomics=user_commitments,
                src_type=src_type,
                source_id=source_id,
                context=context,
                source_ref=source_ref,
                source_thread_id=source_thread_id,
                source_sender=source_sender,
                deal_id=deal_id,
                org_domains=org_domains,
                source_message_id=source_message_id or source_id,
                source_type_raw=source_type,
            )
            created_commitments.extend(composed_rows)
        except ImportError:
            # Composition layer not yet wired — passthrough as single atomics.
            for atomic in user_commitments:
                created = _persist_single_atomic(
                    db, user_id, atomic,
                    output_class=OutputClass.user_commitment,
                    src_type=src_type, source_id=source_id,
                    context=context, source_ref=source_ref,
                    source_thread_id=source_thread_id, source_sender=source_sender,
                    deal_id=deal_id, org_domains=org_domains, source_type_raw=source_type,
                )
                if created is not None:
                    created_commitments.append(created)

    # 4. Holding bucket atomics -> Commitment row with output_class set.
    # For counterparty_commitment atomics with no HubSpot-linked context, we
    # auto-resolve (find existing open context for this counterparty) or
    # auto-create a new one. This unblocks the per-record evaluator + Coverage
    # Gate, which currently never fires when context is None.
    # Local import: counterparty_evaluator imports from this module (circular).
    from app.services.detection.counterparty_evaluator import (
        _apply_ownership_gate,
        assess_atomic_ownership,
    )
    for oc, atomic in holding_atomics:
        effective_context = context
        ownership_verdict = None
        if oc == OutputClass.counterparty_commitment:
            # This path historically had NO confidence bar, which made the v2.6
            # post-filter's demotion inert here (persisted anyway, contextless).
            # Drop explicitly-low counterparty atomics — same direction as the
            # medium+ bar on the other two WOO creation paths, but narrower:
            # a missing/absent confidence dict still persists (fail-open).
            conf = atomic.confidence or {}
            actor_c = str(conf.get("actor", "")).lower()
            action_c = str(conf.get("action", "")).lower()
            if actor_c in ("low", "very_low") or action_c in ("low", "very_low"):
                logger.info(
                    "holding_bucket_skipped_low_confidence",
                    actor=actor_c, action=action_c, flags=atomic.flags,
                    description=(atomic.description or "")[:80],
                )
                continue
            if effective_context is None:
                effective_context = _resolve_or_create_context_for_counterparty(
                    db, user_id, atomic, source_id,
                )
            # WOO Gate C — project/owner verdict for THIS atomic on the primary inbound
            # path, written onto it before persist (→ Commitment.ownership); fail-open.
            ownership_verdict = await assess_atomic_ownership(
                db, user_id=user_id, context=effective_context, atomic=atomic,
                triggering_message_id=source_id, triggering_thread_id=source_thread_id,
                triggering_message_body=triggering_message_body or atomic.source_text or "",
                triggering_message_from=source_sender or "",
                triggering_message_to=triggering_message_to,
                triggering_message_subject=source_ref or "",
                user_name=user_name or "", user_email=user_email or "",
                org_domains=org_domains, capture=None,
                triggering_message_cc=triggering_message_cc,
                source="inbound_holding_bucket",
            )
        created = _persist_single_atomic(
            db, user_id, atomic,
            output_class=oc,
            src_type=src_type, source_id=source_id,
            context=effective_context, source_ref=source_ref,
            source_thread_id=source_thread_id, source_sender=source_sender,
            deal_id=deal_id, org_domains=org_domains, source_type_raw=source_type,
        )
        if created is not None:
            if oc == OutputClass.counterparty_commitment:
                # A confident not-owner verdict hides the row (recoverable via the
                # suppressed-WOO list) instead of skipping it. Gate B is inert on this
                # path: the plain inbound prompt carries no user_dependency flag.
                _apply_ownership_gate(
                    db, created=created, verdict=ownership_verdict, atomic=atomic,
                    user_id=user_id, context_id=created.primaryContextId,
                    triggering_message_id=source_id, source="inbound_holding_bucket",
                    hide=True,
                )
            created_commitments.append(created)

    if created_commitments:
        logger.info(
            "Commitments persisted (v2.2 path)",
            count=len(created_commitments),
            user_commitments=len(user_commitments),
            holding=len(holding_atomics),
            source_type=source_type,
            source_id=source_id,
        )

    return created_commitments
