"""v2.2 Composition Layer (spec §3).

Groups multiple user_commitment atomics from a single source message into one
coherent commitment when all five composition rules pass. Single-atomic groups
pass through unchanged.

This module exposes two entry points:

- compose_user_commitments() — pure function (no DB, no LLM). Implements R1-R5
  and the anti-composition override. Returns CompositionUnit values that callers
  persist however they wish. This is the surface unit-tested heavily.

- compose_and_persist() — invoked by post_processor. Calls the pure function,
  asks the description synthesizer (Step 5) for composed descriptions, writes
  composed rows + atomic_record in a single transaction. If the transactional
  write fails, falls through to writing each constituent atomic as a standalone
  user_commitment (spec §2.4).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import structlog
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
    CounterpartyKind,
    OutputClass,
    SignalSourceType,
)
from app.services.detection.commitment_detector import DetectedCommitment
from app.services.detection.ownership_cache import ownership_tag_for_atomic

logger = structlog.get_logger()


# v2.2 §3.1: anti-composition override phrase list. Substring match,
# case-insensitive. List version is stamped in rule_match_signature so we
# can grow it via telemetry without breaking older composed rows.
ANTI_COMPOSITION_PHRASES: Tuple[str, ...] = (
    "separately",
    "unrelated",
    "different thread",
    "on a different note",
    "switching gears",
)
ANTI_COMPOSITION_PHRASES_VERSION = "v1"

# v2.2 §3.4: type precedence used when computing the composed commitment's
# `type`. Higher index wins.
TYPE_PRECEDENCE: Tuple[str, ...] = ("response", "meeting_prep", "standard")

# v2.2 §3.1: R4 — atomics with explicit action deadlines must fall within this
# many calendar days of each other.
R4_DEADLINE_WINDOW_DAYS = 7

# v2.2 §3.4: confidence inheritance order from worst to best.
_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}


@dataclass
class CompositionUnit:
    """One element returned by the rule engine.

    is_composed = True iff this is a multi-atomic composition. Singletons (R5
    fail) and groups split by R2/R3/R4/anti-override are returned with
    is_composed = False; the caller persists each atomic in `atomics` as a
    single-atomic Commitment row.
    """
    is_composed: bool
    atomics: List[DetectedCommitment]
    # Resolved counterparty for this group (when composed) or for the lone
    # atomic (when passthrough). May be None on passthroughs whose source
    # atomic had no counterparty.
    counterparty_name: Optional[str]
    counterparty_email_or_domain: Optional[str]
    counterparty_kind: Optional[CounterpartyKind]
    context_label: Optional[str]
    # Composed-only fields. None for passthroughs.
    composed_type: Optional[str] = None  # CommitmentType value
    composed_confidence: Optional[Dict[str, str]] = None
    composed_flags: List[str] = field(default_factory=list)
    composed_deadline_iso: Optional[str] = None
    rule_match_signature: Dict[str, Any] = field(default_factory=dict)


def _classify_counterparty_kind(
    counterparty_email_or_domain: Optional[str],
    org_domains: List[str],
) -> Optional[CounterpartyKind]:
    """Same logic as post_processor; duplicated to keep this module pure (no
    cross-import). Returns None when no counterparty is set."""
    if not counterparty_email_or_domain:
        return None
    val = counterparty_email_or_domain.strip().lower()
    if val == "__internal__":
        return CounterpartyKind.sentinel
    domain = val.rsplit("@", 1)[-1] if "@" in val else val
    org_set = {d.lower() for d in (org_domains or [])}
    return CounterpartyKind.internal if domain in org_set else CounterpartyKind.external


def _r2_key(atomic: DetectedCommitment) -> str:
    """R2 — same counterparty. Use email_or_domain when present, else name."""
    if atomic.counterparty_email_or_domain:
        return atomic.counterparty_email_or_domain.strip().lower()
    if atomic.counterparty_name:
        return f"name::{atomic.counterparty_name.strip().lower()}"
    # No counterparty -> own bucket so unknowns never compose with each other.
    return f"unknown::{id(atomic)}"


def _r3_key(atomic: DetectedCommitment, org_domains: List[str]) -> Tuple[str, str]:
    """R3 — same context. External: counterparty domain (account). Internal /
    sentinel: context_label. Returns a 2-tuple to make the kind explicit in the
    grouping key (so internal 'Acme deal' and external 'acme.com' never collide).
    """
    kind = _classify_counterparty_kind(atomic.counterparty_email_or_domain, org_domains)
    if kind == CounterpartyKind.external:
        cp = atomic.counterparty_email_or_domain or ""
        domain = cp.rsplit("@", 1)[-1].lower()
        return ("ext", domain)
    if kind == CounterpartyKind.internal:
        return ("int", (atomic.context_label or "").strip().lower())
    if kind == CounterpartyKind.sentinel:
        return ("sentinel", (atomic.context_label or "").strip().lower())
    # Unknown counterparty -> isolated by atomic identity.
    return ("unknown", str(id(atomic)))


def _parse_sender(source_sender: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parse 'Name <email>' (or a bare email) into (name, lowercased email)."""
    import re
    if not source_sender:
        return (None, None)
    s = source_sender.strip()
    m = re.match(r'^\s*([^<]+?)\s*<([^>]+)>\s*$', s)
    if m:
        return (m.group(1).strip().strip('"\'') or None, m.group(2).strip().lower())
    if "@" in s:
        return (None, s.lower())
    return (s or None, None)


def _dominant_counterparty(
    atomics: List[DetectedCommitment],
) -> Tuple[Optional[str], Optional[str]]:
    """The (name, email_or_domain) shared by the most atomics; ties → first seen.
    Fallback for email-level composition when the envelope sender can't be parsed."""
    counts: Dict[str, int] = {}
    rep: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    for a in atomics:
        key = (a.counterparty_email_or_domain or "").strip().lower() or (a.counterparty_name or "").strip().lower()
        if not key:
            continue
        counts[key] = counts.get(key, 0) + 1
        rep.setdefault(key, (a.counterparty_name, a.counterparty_email_or_domain))
    if not counts:
        return (None, None)
    top = max(counts.items(), key=lambda kv: kv[1])[0]
    return rep[top]


def _has_anti_composition_phrase(atomics: List[DetectedCommitment]) -> Optional[str]:
    """Returns the matched phrase if any atomic's source_text contains one of
    the override phrases, else None. Case-insensitive substring match."""
    for atomic in atomics:
        haystack = (atomic.source_text or "").lower()
        for phrase in ANTI_COMPOSITION_PHRASES:
            if phrase in haystack:
                return phrase
    return None


def _r4_temporal_coherence(group: List[DetectedCommitment]) -> Tuple[bool, Optional[str]]:
    """R4 — atomics with explicit deadlines must fall within 7 calendar days of
    each other. Atomics without deadlines pass freely.

    Returns (passed, composed_deadline_iso). When fewer than 2 atomics have
    deadlines, R4 trivially passes and composed_deadline_iso is the min of the
    available deadlines (or None).
    """
    deadlines: List[date] = []
    for atomic in group:
        if not atomic.action_deadline_iso:
            continue
        try:
            d = datetime.strptime(atomic.action_deadline_iso, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        deadlines.append(d)

    if len(deadlines) < 2:
        chosen = min(deadlines).isoformat() if deadlines else None
        return True, chosen

    span = (max(deadlines) - min(deadlines)).days
    if span > R4_DEADLINE_WINDOW_DAYS:
        return False, None
    return True, min(deadlines).isoformat()


def _compose_type(group: List[DetectedCommitment]) -> str:
    """v2.2 §3.4: type precedence standard > meeting_prep > response.
    Returns the winning type as a string (CommitmentType value)."""
    best_rank = -1
    best_type = "standard"
    for atomic in group:
        try:
            rank = TYPE_PRECEDENCE.index(atomic.type)
        except ValueError:
            # Non-user_commitment type shouldn't reach this layer; defensive default.
            continue
        if rank > best_rank:
            best_rank = rank
            best_type = atomic.type
    return best_type


def _compose_confidence(group: List[DetectedCommitment]) -> Dict[str, str]:
    """v2.2 §3.4: min(atomic composite confidences). Returns the per-gate dict
    of the worst-confidence atomic in the group, recomputing composite."""
    worst_rank = 3
    worst_atomic: Optional[DetectedCommitment] = None
    for atomic in group:
        composite = atomic.confidence.get("composite", "medium")
        rank = _CONFIDENCE_RANK.get(composite, 1)
        if rank < worst_rank:
            worst_rank = rank
            worst_atomic = atomic
    if worst_atomic is None:
        return {"action": "medium", "actor": "medium", "temporal": "medium", "composite": "medium"}
    out = dict(worst_atomic.confidence)
    out.setdefault("action", "medium")
    out.setdefault("actor", "medium")
    out.setdefault("temporal", "medium")
    out.setdefault("composite", "medium")
    return out


def _compose_flags(group: List[DetectedCommitment]) -> List[str]:
    """v2.2 §3.4: union of atomic flags. Order is stable: first-seen order.

    v2.4: appends 'is_vague' if ANY atomic in the group carries the vagueness
    flag, so completion-detection thresholds widen for the composed row."""
    seen = set()
    union: List[str] = []
    for atomic in group:
        for flag in atomic.flags:
            if flag not in seen:
                seen.add(flag)
                union.append(flag)
    if any(getattr(a, "is_vague", False) for a in group) and "is_vague" not in seen:
        union.append("is_vague")
    return union


def compose_user_commitments(
    atomics: List[DetectedCommitment],
    source_message_id: str,
    source_channel: str,
    org_domains: List[str],
    sender_name: Optional[str] = None,
    sender_email: Optional[str] = None,
    email_level: bool = False,
) -> List[CompositionUnit]:
    """Pure function. Apply R1-R5 + anti-composition override to a list of
    user_commitment atomics from one source message. R1 (same source) is the
    caller's responsibility — every atomic passed in is assumed to share
    source_message_id. For Slack, the caller is expected to have already
    bucketed by thread + 120s window.
    """
    if not atomics:
        return []

    # R5 — singleton: pass through. Anti-override doesn't fire on a single atomic
    # since the override is about distinguishing multiple intents in one message.
    if len(atomics) == 1:
        a = atomics[0]
        return [CompositionUnit(
            is_composed=False,
            atomics=[a],
            counterparty_name=a.counterparty_name,
            counterparty_email_or_domain=a.counterparty_email_or_domain,
            counterparty_kind=_classify_counterparty_kind(a.counterparty_email_or_domain, org_domains),
            context_label=a.context_label,
            rule_match_signature={
                "decision": "passthrough_singleton",
                "rule_failed": "R5",
                "source_message_id": source_message_id,
                "phrases_version": ANTI_COMPOSITION_PHRASES_VERSION,
            },
        )]

    # Anti-composition override is per-message scope.
    matched_phrase = _has_anti_composition_phrase(atomics)

    units: List[CompositionUnit] = []

    if matched_phrase is not None:
        # All atomics become singletons.
        for a in atomics:
            units.append(CompositionUnit(
                is_composed=False,
                atomics=[a],
                counterparty_name=a.counterparty_name,
                counterparty_email_or_domain=a.counterparty_email_or_domain,
                counterparty_kind=_classify_counterparty_kind(a.counterparty_email_or_domain, org_domains),
                context_label=a.context_label,
                rule_match_signature={
                    "decision": "passthrough_anti_override",
                    "matched_phrase": matched_phrase,
                    "phrases_version": ANTI_COMPOSITION_PHRASES_VERSION,
                    "source_message_id": source_message_id,
                },
            ))
        return units

    # Email-level composition: collapse ALL user_commitment atomics from one inbound
    # email into a SINGLE commitment keyed to the sender, each ask becoming a subtask.
    # The user's deliverable for an inbound email is "respond to the sender"; the
    # per-atomic work-relevant counterparties (Irina, Colin, …) are preserved on the
    # atomics so subtask labels stay attributable. Respects the anti-composition
    # override (handled above) and applies to email only (not meetings). len>=2 here
    # (singletons already returned above).
    if email_level and source_channel == "email":
        m_name, m_eod = sender_name, sender_email
        if not m_eod and not m_name:
            m_name, m_eod = _dominant_counterparty(atomics)
        _, composed_deadline = _r4_temporal_coherence(atomics)
        return [CompositionUnit(
            is_composed=True,
            atomics=atomics,
            counterparty_name=m_name,
            counterparty_email_or_domain=m_eod,
            counterparty_kind=_classify_counterparty_kind(m_eod, org_domains),
            context_label=next((a.context_label for a in atomics if a.context_label), None),
            composed_type=_compose_type(atomics),
            composed_confidence=_compose_confidence(atomics),
            composed_flags=_compose_flags(atomics),
            composed_deadline_iso=composed_deadline,
            rule_match_signature={
                "decision": "composed_email_level",
                "source_message_id": source_message_id,
                "atomic_count": len(atomics),
                "sender_email": m_eod,
                "phrases_version": ANTI_COMPOSITION_PHRASES_VERSION,
            },
        )]

    # Bucket by R2 + R3 grouping key.
    groups: Dict[Tuple[str, Tuple[str, str]], List[DetectedCommitment]] = {}
    for atomic in atomics:
        key = (_r2_key(atomic), _r3_key(atomic, org_domains))
        groups.setdefault(key, []).append(atomic)

    for (r2k, r3k), group in groups.items():
        if len(group) == 1:
            a = group[0]
            units.append(CompositionUnit(
                is_composed=False,
                atomics=[a],
                counterparty_name=a.counterparty_name,
                counterparty_email_or_domain=a.counterparty_email_or_domain,
                counterparty_kind=_classify_counterparty_kind(a.counterparty_email_or_domain, org_domains),
                context_label=a.context_label,
                rule_match_signature={
                    "decision": "passthrough_split",
                    "rule_failed": "R2_or_R3",  # group of 1 means no peers shared R2+R3 keys
                    "r2_key": r2k,
                    "r3_key": list(r3k),
                    "source_message_id": source_message_id,
                    "phrases_version": ANTI_COMPOSITION_PHRASES_VERSION,
                },
            ))
            continue

        # Group has >= 2 atomics with matching R2 + R3. Check R4.
        r4_pass, composed_deadline = _r4_temporal_coherence(group)
        if not r4_pass:
            # Split — pass each atomic through individually.
            for a in group:
                units.append(CompositionUnit(
                    is_composed=False,
                    atomics=[a],
                    counterparty_name=a.counterparty_name,
                    counterparty_email_or_domain=a.counterparty_email_or_domain,
                    counterparty_kind=_classify_counterparty_kind(a.counterparty_email_or_domain, org_domains),
                    context_label=a.context_label,
                    rule_match_signature={
                        "decision": "passthrough_split",
                        "rule_failed": "R4",
                        "r2_key": r2k,
                        "r3_key": list(r3k),
                        "source_message_id": source_message_id,
                        "phrases_version": ANTI_COMPOSITION_PHRASES_VERSION,
                    },
                ))
            continue

        # All rules pass — compose.
        # Counterparty fields: take from first atomic (all share by R2). For the
        # name, prefer the longest non-empty form across the group to avoid
        # accidentally picking "Priya" over "Priya Nair".
        cp_name = max(
            (a.counterparty_name for a in group if a.counterparty_name),
            key=lambda s: len(s),
            default=None,
        )
        cp_eod = next((a.counterparty_email_or_domain for a in group if a.counterparty_email_or_domain), None)
        cp_kind = _classify_counterparty_kind(cp_eod, org_domains)
        ctx_label = next((a.context_label for a in group if a.context_label), None)

        units.append(CompositionUnit(
            is_composed=True,
            atomics=group,
            counterparty_name=cp_name,
            counterparty_email_or_domain=cp_eod,
            counterparty_kind=cp_kind,
            context_label=ctx_label,
            composed_type=_compose_type(group),
            composed_confidence=_compose_confidence(group),
            composed_flags=_compose_flags(group),
            composed_deadline_iso=composed_deadline,
            rule_match_signature={
                "decision": "composed",
                "rules_passed": ["R1", "R2", "R3", "R4", "R5"],
                "r2_key": r2k,
                "r3_key": list(r3k),
                "atomic_count": len(group),
                "phrases_version": ANTI_COMPOSITION_PHRASES_VERSION,
                "source_message_id": source_message_id,
            },
        ))

    return units


# ============================================================================
# Persistence layer — uses the pure function above + description synthesizer
# ============================================================================

def _atomic_to_record(atomic: DetectedCommitment) -> Dict[str, Any]:
    """Serialize a DetectedCommitment into the atomic_record JSONB payload that
    enables manual Split. Preserves enough of the per-atomic LLM output to
    recreate a standalone commitment from it later (spec §2.4)."""
    return {
        "type": atomic.type,
        "direction": atomic.direction,
        "explicit_or_implicit": atomic.explicit_or_implicit,
        "description": atomic.description,
        "source_text": atomic.source_text,
        "title": atomic.title,
        "estimated_minutes": atomic.estimated_minutes,
        "flags": list(atomic.flags),
        "confidence": dict(atomic.confidence),
        "output_class": atomic.output_class,
        "counterparty_name": atomic.counterparty_name,
        "counterparty_email_or_domain": atomic.counterparty_email_or_domain,
        "context_label": atomic.context_label,
        "action_deadline_iso": atomic.action_deadline_iso,
    }


def _persist_single_atomic_fallback(
    db: Session,
    user_id,
    atomic: DetectedCommitment,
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
    """Local copy of post_processor._persist_single_atomic to avoid a circular
    import. Kept narrow — only the fields we need."""
    # Defer-import to dodge the cycle.
    from app.services.detection.post_processor import _persist_single_atomic
    return _persist_single_atomic(
        db, user_id, atomic,
        output_class=OutputClass.user_commitment,
        src_type=src_type, source_id=source_id,
        context=context, source_ref=source_ref,
        source_thread_id=source_thread_id, source_sender=source_sender,
        deal_id=deal_id, org_domains=org_domains, source_type_raw=source_type_raw,
    )


def compose_and_persist(
    db: Session,
    user_id,
    atomics: List[DetectedCommitment],
    src_type: SignalSourceType,
    source_id: str,
    context: Optional[Context],
    source_ref: Optional[str],
    source_thread_id: Optional[str],
    source_sender: Optional[str],
    deal_id: Optional[str],
    org_domains: List[str],
    source_message_id: str,
    source_type_raw: str,
) -> List[Commitment]:
    """Persist user_commitment atomics through the Composition Layer.

    Invoked by post_processor.process_detected_commitments when the v2.2 flag is
    on. Returns the list of persisted Commitment rows.
    """
    channel = "email" if src_type == SignalSourceType.email else (
        "meeting" if src_type == SignalSourceType.meeting else "manual"
    )
    sender_name, sender_email = _parse_sender(source_sender)
    units = compose_user_commitments(
        atomics=atomics,
        source_message_id=source_message_id,
        source_channel=channel,
        org_domains=org_domains,
        sender_name=sender_name,
        sender_email=sender_email,
        email_level=settings.ENABLE_EMAIL_LEVEL_COMPOSITION,
    )

    created: List[Commitment] = []

    # Lazily import the description synthesizer; Step 5 ships the real one.
    try:
        from app.services.detection.description_synthesizer import synthesize_description
    except ImportError:
        synthesize_description = None  # type: ignore[assignment]

    for unit in units:
        if not unit.is_composed:
            # Passthrough — write each atomic as a standalone user_commitment row.
            for atomic in unit.atomics:
                row = _persist_single_atomic_fallback(
                    db, user_id, atomic,
                    src_type=src_type, source_id=source_id,
                    context=context, source_ref=source_ref,
                    source_thread_id=source_thread_id, source_sender=source_sender,
                    deal_id=deal_id, org_domains=org_domains, source_type_raw=source_type_raw,
                )
                if row is not None:
                    created.append(row)
            _log_decision(db, user_id, unit, source_id)
            continue

        # Composed group — synthesize description + write transactionally.
        if synthesize_description is not None:
            desc_result = synthesize_description(
                db=db,
                user_id=user_id,
                atomics=unit.atomics,
                counterparty_name=unit.counterparty_name or "team",
                composed_type=unit.composed_type or "standard",
            )
            description = desc_result.description
            description_source = desc_result.source
            llm_model_name = desc_result.model_name
        else:
            # Step 5 not yet wired — fall back to template.
            description = f"Respond to {unit.counterparty_name or 'team'} (multiple items)"
            description_source = "fallback"
            llm_model_name = None

        # Thread-level dedup (v2.7) — the composed path persists directly and would
        # otherwise bypass the check _persist_single_atomic runs for standalone rows.
        # A follow-up "Re:" re-emitting the same multi-item ask must not resurrect a
        # card the user already dismissed (the Natalia-thread prod bug).
        from app.services.detection.post_processor import _is_thread_duplicate
        if source_thread_id and _is_thread_duplicate(
            db, user_id, source_thread_id, description
        ):
            logger.info(
                "thread_dedup_skipped_composed",
                source_id=source_id,
                thread_id=source_thread_id,
                description=(description or "")[:80],
            )
            continue

        composed = _build_composed_commitment(
            user_id=user_id,
            unit=unit,
            description=description,
            src_type=src_type,
            source_id=source_id,
            context=context,
            source_ref=source_ref,
            source_thread_id=source_thread_id,
            source_sender=source_sender,
            deal_id=deal_id,
            org_domains=org_domains,
            source_message_id=source_message_id,
            llm_model_name=llm_model_name,
            description_source=description_source,
        )

        # Transactional write: composed row + atomic_record + detected event +
        # composition_composed event must all land together. On any failure roll
        # back to a SAVEPOINT and write each atomic as standalone (spec §2.4).
        savepoint = db.begin_nested()
        try:
            db.add(composed)
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=composed.id,
                userId=user_id,
                eventType=CommitmentEventType.detected,
                actor="system",
                payload={
                    "source_type": source_type_raw,
                    "source_id": source_id,
                    "type": unit.composed_type,
                    "output_class": OutputClass.user_commitment.value,
                    "composition_origin": CompositionOrigin.composed.value,
                    "atomic_count": len(unit.atomics),
                },
            ))
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=composed.id,
                userId=user_id,
                eventType=CommitmentEventType.composition_composed,
                actor="system",
                payload={
                    "rule_match_signature": unit.rule_match_signature,
                    "atomic_count": len(unit.atomics),
                    "description_source": description_source,
                    "source_message_id": source_message_id,
                },
            ))
            if description_source == "fallback":
                db.add(CommitmentEventLog(
                    id=uuid.uuid4(),
                    commitmentId=composed.id,
                    userId=user_id,
                    eventType=CommitmentEventType.composition_description_fallback,
                    actor="system",
                    payload={
                        "source_message_id": source_message_id,
                        "atomic_count": len(unit.atomics),
                    },
                ))
            savepoint.commit()
            created.append(composed)
            _log_decision(db, user_id, unit, source_id)
        except Exception as exc:
            savepoint.rollback()
            logger.error(
                "composition_persist_failed_falling_through_to_standalones",
                error=str(exc),
                source_id=source_id,
                atomic_count=len(unit.atomics),
            )
            for atomic in unit.atomics:
                row = _persist_single_atomic_fallback(
                    db, user_id, atomic,
                    src_type=src_type, source_id=source_id,
                    context=context, source_ref=source_ref,
                    source_thread_id=source_thread_id, source_sender=source_sender,
                    deal_id=deal_id, org_domains=org_domains, source_type_raw=source_type_raw,
                )
                if row is not None:
                    created.append(row)

    return created


def _build_composed_commitment(
    user_id,
    unit: CompositionUnit,
    description: str,
    src_type: SignalSourceType,
    source_id: str,
    context: Optional[Context],
    source_ref: Optional[str],
    source_thread_id: Optional[str],
    source_sender: Optional[str],
    deal_id: Optional[str],
    org_domains: List[str],
    source_message_id: str,
    llm_model_name: Optional[str],
    description_source: str,
) -> Commitment:
    composed_type = CommitmentType(unit.composed_type or "standard")
    # All user_commitment atomics in v2.2 are direction=made (the user is the actor
    # by definition once Gate 2 inbound suppression has dropped sender-as-actor
    # atomics). Use the first atomic's value defensively.
    direction = CommitmentDirection(unit.atomics[0].direction) if unit.atomics else CommitmentDirection.made
    explicit = CommitmentExplicitness(unit.atomics[0].explicit_or_implicit) if unit.atomics else CommitmentExplicitness.explicit

    # composed deadline -> deadlines JSONB column on the commitment row.
    deadlines_payload = None
    if unit.composed_deadline_iso:
        deadlines_payload = {"explicit_deadline": unit.composed_deadline_iso}

    # Title — use the synthesized composed description so the master reads as the
    # overarching commitment ("Respond to Robin on …"), not just the first sub-ask.
    title = (description[:80] if description else (unit.atomics[0].title if unit.atomics else ""))
    # Estimated minutes — sum across atomics (composed work is bigger).
    em = sum(int(a.estimated_minutes or 15) for a in unit.atomics) or 15
    if em > 60:
        em = 60

    composition_metadata = {
        "rule_match_signature": unit.rule_match_signature,
        "llm_description_model": llm_model_name,
        "llm_description_prompt_version": "compose_desc_v1",
        "atomic_count": len(unit.atomics),
        "source_message_id": source_message_id,
        "description_source": description_source,
        # Captured so accept-time telemetry can detect post-creation edits to
        # the description (spec §3.7 — description acceptance rate).
        "original_description": description,
    }

    return Commitment(
        id=uuid.uuid4(),
        userId=user_id,
        primaryContextId=context.id if context else None,
        type=composed_type,
        direction=direction,
        explicitOrImplicit=explicit,
        description=description,
        sourceText="\n---\n".join(a.source_text for a in unit.atomics if a.source_text),
        # v2.8: the composed card shows one rationale — take the first atomic's generated why.
        detectionReasoning=next((a.why for a in unit.atomics if getattr(a, "why", None)), None),
        flags=unit.composed_flags or None,
        confidence=unit.composed_confidence or None,
        status=CommitmentStatus.detected,
        deadlines=deadlines_payload,
        sourceType=src_type,
        sourceId=source_id,
        title=title,
        estimatedMinutes=em,
        sourceRef=source_ref,
        sourceThreadId=source_thread_id,
        sourceSender=source_sender,
        dealId=deal_id,
        outputClass=OutputClass.user_commitment,
        compositionOrigin=CompositionOrigin.composed,
        atomicRecord=[_atomic_to_record(a) for a in unit.atomics],
        compositionMetadata=composition_metadata,
        # Composed cards are user commitments (never gated): the first atomic's raw v2.9
        # tag, mirroring detectionReasoning above.
        ownership=ownership_tag_for_atomic(unit.atomics[0]) if unit.atomics else None,
        counterpartyName=unit.counterparty_name,
        counterpartyEmailOrDomain=unit.counterparty_email_or_domain,
        counterpartyKind=unit.counterparty_kind,
    )


def _log_decision(db: Session, user_id, unit: CompositionUnit, source_id: str) -> None:
    """v2.2 §3.7: per source-message composition_decision event for telemetry."""
    try:
        db.add(CommitmentEventLog(
            id=uuid.uuid4(),
            commitmentId=None,
            userId=user_id,
            eventType=CommitmentEventType.composition_decision,
            actor="system",
            payload={
                "source_id": source_id,
                "is_composed": unit.is_composed,
                "atomic_count": len(unit.atomics),
                "rule_match_signature": unit.rule_match_signature,
            },
        ))
    except Exception as exc:
        logger.warning("composition_decision_log_failed", error=str(exc), source_id=source_id)
