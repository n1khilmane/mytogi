"""Per-email orchestration for Ch2 (outbound match) and Ch3 (inbound implicit).

Both channels share the same skeleton:
  1. Hard gate: find open commitments whose counterparty matches the email's
     relevant party. Skip the rest at zero LLM cost.
  2. Suppression check: drop commitments where this exact (artifactId, channel)
     pair was previously closed-then-undone — user said no, keep it that way.
  3. Run the LLM classifier on each surviving candidate (bounded concurrency).
  4. Route via thresholds: high → auto-close, medium → confirm prompt, low → log.
  5. Ch2 additional step: tiebreak when multiple commitments score high to the
     same recipient, only auto-close the top one if its margin is decisive.

The caller is intentionally fire-and-forget on errors — a stray classifier
crash on commitment X must not block detection on commitment Y or break the
parent email scan. All errors are logged + recorded in model_invocations.
"""
import asyncio
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Dict, List, Optional, Tuple
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    ClosureChannel,
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    CounterpartyKind,
    OutputClass,
)
from app.realtime import (
    COMMITMENT_COMPLETED,
    COMMITMENT_CONFIRM_PROMPTED,
    emit_to_user,
)
from app.services.ai.invocation_capture import CaptureContext
from app.services.detection.completion_detector import (
    CompletionDetectionResult,
    detect_completion,
)
from app.services.detection.completion_gate import (
    any_recipient_matches,
    commitment_matches_party,
)
from app.services.detection.completion_service import (
    apply_completion,
    is_artifact_suppressed,
    threshold_for,
)

logger = structlog.get_logger()


@dataclass
class _Candidate:
    """One open commitment + its classifier result. Used for tiebreaking."""
    commitment: Commitment
    result: CompletionDetectionResult
    matched_recipient: Optional[str] = None
    # Ch3 only: "counterparty" (a listed holder wrote) or "third_party" (someone else in the
    # thread — never auto-closes). `sender_relation` tells the prompt who that someone is.
    sender_role: str = "counterparty"
    sender_relation: Optional[str] = None


_FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
             "icloud.com", "me.com", "proton.me", "protonmail.com", "gmx.de", "gmx.net", "web.de"}
_AUTOMATED_LOCAL_PARTS = ("noreply", "no-reply", "no_reply", "donotreply", "do-not-reply", "mailer-daemon",
                          "notification", "bounce", "postmaster", "calendar", "drive-shares")


def _bare_email(raw: Optional[str]) -> str:
    """'Name <a@x.com>' / 'a@x.com' → 'a@x.com' (lower-cased)."""
    addr = parseaddr(raw or "")[1] or (raw or "")
    return addr.strip().lower()


def _is_automated_sender(sender: str) -> bool:
    local = sender.split("@", 1)[0]
    return any(p in local for p in _AUTOMATED_LOCAL_PARTS)


def _sender_relation(sender: str, commitment: Commitment, org_domains: Optional[List[str]]) -> str:
    """How a third-party sender relates to the parties — for the prompt, not for routing."""
    dom = sender.rsplit("@", 1)[-1] if "@" in sender else ""
    # A freemail domain is nobody's organisation (a gmail.com user's org_domains seed is gmail.com).
    if dom and dom not in _FREEMAIL and dom in {d.lower() for d in (org_domains or [])}:
        return "same_org_as_user"
    cp = (commitment.counterpartyEmailOrDomain or "").strip().lower()
    cp_dom = cp.rsplit("@", 1)[-1] if "@" in cp else cp
    if dom and cp_dom and dom == cp_dom and dom not in _FREEMAIL:
        return "same_domain_as_counterparty"
    return "other"


def _open_commitments_for_user(db: Session, user_id: UUID) -> List[Commitment]:
    """Fetch all user_commitment rows that are still open (detected | pending).

    Filtered to output_class=user_commitment because the spec scopes V1 to
    USER commitments only — counterparty/context_event/deferred_intent rows
    have their own (out-of-scope) completion lifecycles. The index
    idx_commitment_open_lookup covers this query."""
    return (
        db.query(Commitment)
        .filter(
            Commitment.userId == user_id,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.outputClass == OutputClass.user_commitment,
        )
        .all()
    )


def _same_thread(a: Optional[str], b: Optional[str]) -> bool:
    """Both raw Gmail thread ids present and equal (normalized). Single source of
    truth for thread comparison — used by location scoping and out-of-thread routing."""
    _a = (a or "").strip().lower()
    _b = (b or "").strip().lower()
    return bool(_a) and _a == _b


def _scope_candidates_by_location(
    candidates: List[Tuple[Commitment, Optional[str]]],
    thread_id: Optional[str],
) -> List[Tuple[Commitment, Optional[str]]]:
    """Scope completion candidates by LOCATION (spec §User Commitment Detection):

      - In-thread (commitment.sourceThreadId == the triggering email's thread):
        eligible whether ACCEPTED or merely SUGGESTED (detected). Detecting fulfilment
        on the same thread before the user accepts is good UX.
      - Out-of-thread (different/unknown thread): eligible ONLY if the user has ACCEPTED
        the commitment (acceptedAt set). A suggested commitment the user has never seen
        must NOT be completed by activity in an unrelated thread — that is exactly the
        "alien, un-verifiable completed item" this scoping removes.

    'accepted' == acceptedAt is not None (⇔ status pending). sourceThreadId and thread_id
    are both raw Gmail thread ids."""
    scoped: List[Tuple[Commitment, Optional[str]]] = []
    for (c, m) in candidates:
        in_thread = _same_thread(c.sourceThreadId, thread_id)
        accepted = c.acceptedAt is not None
        if in_thread or accepted:
            scoped.append((c, m))
    return scoped


def _is_internal_recipient(
    party_email: str,
    org_domains: List[str],
) -> bool:
    """True if the email's domain is in the user's org. Used by Ch2 to skip
    internal-coworker sends per the V1 product decision (multi-party
    splitting deferred to a future spec)."""
    if "@" not in party_email:
        return False
    domain = party_email.rsplit("@", 1)[-1].lower()
    return domain in {d.lower() for d in org_domains}


async def _run_classifier_pool(
    candidates: List[Tuple[Commitment, Optional[str]]],
    *,
    email_subject: str,
    email_from: str,
    email_to: str,
    email_body: str,
    prior_turn: Optional[str],
    channel: str,
    capture: CaptureContext,
    roles: Optional[Dict] = None,
    user_identity: Optional[str] = None,
    org_domains: Optional[List[str]] = None,
) -> List[_Candidate]:
    """Fan out the classifier across candidates with a concurrency cap.

    Bounded so a single email with N matching open commitments doesn't fire
    N parallel Gemini calls — that path leads to rate limits and runaway cost.
    Settings-driven so we can tune from prod without code change."""
    sem = asyncio.Semaphore(settings.COMPLETION_CLASSIFIER_CONCURRENCY)

    async def _one(commitment: Commitment, matched: Optional[str]) -> _Candidate:
        role = (roles or {}).get(commitment.id, "counterparty")
        relation = _sender_relation(matched or "", commitment, org_domains) if role == "third_party" else None
        async with sem:
            # Stamp the commitment id into the capture context so the
            # model_invocations row links back to the commitment we judged.
            scoped_capture = CaptureContext(
                db=capture.db,
                user_id=capture.user_id,
                email_processed_id=capture.email_processed_id,
                commitment_id=commitment.id,
            )
            result = await detect_completion(
                commitment_title=commitment.title or commitment.description[:80],
                commitment_description=commitment.description,
                commitment_source_text=commitment.sourceText,
                commitment_deadlines=commitment.deadlines,
                commitment_counterparty_name=commitment.counterpartyName,
                commitment_counterparty_id=commitment.counterpartyEmailOrDomain,
                commitment_is_vague="is_vague" in (commitment.flags or []),
                email_subject=email_subject,
                email_from=email_from,
                email_to=email_to,
                email_body=email_body,
                prior_turn=prior_turn,
                channel=channel,
                capture=scoped_capture,
                sender_role=role,
                sender_relation=relation,
                user_identity=user_identity,
            )
            return _Candidate(
                commitment=commitment, result=result, matched_recipient=matched,
                sender_role=role, sender_relation=relation,
            )

    return await asyncio.gather(*(_one(c, m) for c, m in candidates))


def _route_one(
    db: Session,
    cand: _Candidate,
    *,
    channel: ClosureChannel,
    artifact_id: str,
    thread_id: Optional[str],
    actor: str = "system",
) -> Tuple[str, Optional[str]]:
    """Apply threshold routing for a single classifier result.

    Returns (decision, undoUntilIso) where decision is one of:
      "auto_closed" — high confidence, full coverage. Commitment closed.
      "confirm_prompted" — medium confidence (or high + partial). Prompt logged.
      "below_threshold" — logged for training only, no UI surfacing.

    Does NOT commit. The caller must db.commit() once after routing all
    candidates so the entire fan-out is atomic.
    """
    commitment = cand.commitment
    result = cand.result
    high = threshold_for(commitment, level="high")
    medium = threshold_for(commitment, level="medium")

    # Partial coverage NEVER auto-closes (spec §Partial Completion).
    # Demoted to confirm-prompt regardless of confidence.
    is_partial = result.coverage == "partial"
    # Someone else in the thread (not a listed holder) delivered: a prompt at most, never a
    # silent close — the user confirms, and the close is tagged completed_by_other.
    third = cand.sender_role == "third_party"

    if not is_partial and not third and result.match_confidence >= high and result.coverage == "full":
        _, undo_deadline = apply_completion(
            db,
            commitment=commitment,
            channel=channel,
            actor=actor,
            confidence=result.match_confidence,
            coverage=result.coverage,
            artifact_id=artifact_id,
            reasoning=result.reasoning,
            model_invocation_id=result.invocation_id,
        )
        return "auto_closed", undo_deadline.isoformat()

    # "No longer needed" (moot) — an inbound counterparty reply withdrew the ask
    # (distinct from the user fulfilling it). Auto-close with the undo window, tagged
    # closure_reason=no_longer_needed. Fulfillment (above) wins if both fire. Dark until
    # the labeled eval passes; only ever routes on inbound_implicit.
    if (
        channel == ClosureChannel.inbound_implicit
        and not third
        and settings.ENABLE_COMPLETION_CANCELLATION
        and result.cancellation_confidence >= settings.COMPLETION_CANCELLATION_THRESHOLD
    ):
        _, undo_deadline = apply_completion(
            db,
            commitment=commitment,
            channel=channel,
            actor=actor,
            confidence=result.cancellation_confidence,
            coverage="none",
            artifact_id=artifact_id,
            reasoning=result.reasoning,
            model_invocation_id=result.invocation_id,
            closure_reason="no_longer_needed",
        )
        return "auto_closed", undo_deadline.isoformat()

    # Out-of-thread match: an email on a DIFFERENT thread than the one that spawned
    # the commitment is a weak topical match by construction — Sep 2026 prod: two
    # bogus confirm prompts in one day (wrong_email feedback) from cross-thread sent
    # mail to the same recipient. Such a candidate must clear the HIGH bar to surface
    # a prompt; below that it falls through to the log-only branch (training capture
    # keeps working). Same-thread routing unchanged.
    out_of_thread = (
        bool((commitment.sourceThreadId or "").strip())
        and bool((thread_id or "").strip())
        and not _same_thread(commitment.sourceThreadId, thread_id)
    )
    prompt_bar = high if (
        out_of_thread and settings.ENABLE_COMPLETION_OUT_OF_THREAD_STRICT
    ) else medium

    if result.match_confidence >= prompt_bar:
        # Use a distinct event type for partial vs medium-confidence so
        # analytics can separate the two failure modes. Both surface a
        # confirm prompt in the sidebar.
        event_type = (
            CommitmentEventType.completion_partial_prompted if is_partial
            else CommitmentEventType.completion_confirm_prompted
        )
        db.add(CommitmentEventLog(
            commitmentId=commitment.id,
            userId=commitment.userId,
            eventType=event_type,
            actor=actor,
            payload={
                "channel": channel.value,
                "confidence": result.match_confidence,
                "coverage": result.coverage,
                "reasoning": result.reasoning[:2000],
                "artifact_id": artifact_id,
                "thread_id": thread_id,
                "model_invocation_id": (
                    str(result.invocation_id) if result.invocation_id else None
                ),
                "sender_role": cand.sender_role,
                "sender": cand.matched_recipient,
                "closure_reason": "completed_by_other" if third else None,
                "surfaced": True,
            },
        ))
        return "confirm_prompted", None

    # Below threshold — still log for training capture, but with surfaced=false
    # so the GET /completion-prompts endpoint doesn't pick it up.
    db.add(CommitmentEventLog(
        commitmentId=commitment.id,
        userId=commitment.userId,
        eventType=CommitmentEventType.completion_confirm_prompted,
        actor=actor,
        payload={
            "channel": channel.value,
            "confidence": result.match_confidence,
            "coverage": result.coverage,
            "reasoning": result.reasoning[:2000],
            "artifact_id": artifact_id,
            "thread_id": thread_id,
            "model_invocation_id": (
                str(result.invocation_id) if result.invocation_id else None
            ),
            "sender_role": cand.sender_role,
            "sender": cand.matched_recipient,
            "closure_reason": "completed_by_other" if third else None,
            "surfaced": False,
        },
    ))
    return "below_threshold", None


def _apply_tiebreak(candidates: List[_Candidate]) -> List[_Candidate]:
    """Multi-commitment tiebreak (spec §Channel 2 / Multi-commitment tiebreak).

    Groups candidates by matched_recipient. Within a group where 2+ candidates
    exceed the high threshold, only the top one survives as a "high" — unless
    its margin over second place is < TIEBREAK_MARGIN, in which case ALL group
    members are demoted to medium (forces a user disambiguation prompt).

    Operates in-place: returns the same candidate list with `result.coverage`
    forced to "partial" on demoted candidates so _route_one falls into the
    confirm-prompt branch. (We could also just lower their confidence below
    `high`, but flipping coverage produces a cleaner audit trail in the event
    payload: "partial → must confirm" vs "high but tied → must disambiguate".)

    Returns the (possibly mutated) candidates list."""
    by_recipient: dict[str, List[_Candidate]] = {}
    for c in candidates:
        if c.matched_recipient is None:
            continue
        by_recipient.setdefault(c.matched_recipient, []).append(c)

    for recipient, group in by_recipient.items():
        if len(group) < 2:
            continue
        high_in_group = [
            c for c in group
            if c.result.match_confidence >= threshold_for(c.commitment, level="high")
            and c.result.coverage == "full"
        ]
        if len(high_in_group) < 2:
            continue
        # Sort highest-first; if top-vs-second margin is too tight, demote all.
        high_in_group.sort(key=lambda c: -c.result.match_confidence)
        top = high_in_group[0]
        second = high_in_group[1]
        margin = top.result.match_confidence - second.result.match_confidence
        if margin < settings.COMPLETION_TIEBREAK_MARGIN:
            # Demote ALL high candidates in this group to a confirm prompt.
            for c in high_in_group:
                logger.info(
                    "completion_tiebreak_demoted",
                    recipient=recipient,
                    commitment_id=str(c.commitment.id),
                    confidence=c.result.match_confidence,
                    margin=margin,
                )
                # Drop coverage to partial so _route_one routes to confirm path.
                c.result.coverage = "partial"
        else:
            # Keep top as auto-close; demote the rest to medium so the user
            # only sees the second-place if they reject the auto-close.
            for c in high_in_group[1:]:
                c.result.coverage = "partial"

    return candidates


async def _emit_routing_events(
    user_id: UUID,
    decisions: List[Tuple[_Candidate, str, Optional[str]]],
    channel: ClosureChannel,
    artifact_id: str,
    thread_id: Optional[str],
) -> None:
    """Push Socket.IO events for each auto-close / confirm-prompt decision.

    Run after db.commit() so the receiving client can re-fetch and find the
    updated state. Emit failures are swallowed — the DB state is the source
    of truth and a missed socket emit recovers on the next page load."""
    for cand, decision, undo_iso in decisions:
        try:
            if decision == "auto_closed":
                await emit_to_user(str(user_id), COMMITMENT_COMPLETED, {
                    "id": str(cand.commitment.id),
                    "channel": channel.value,
                    "confidence": cand.result.match_confidence,
                    "undoUntil": undo_iso,
                })
            elif decision == "confirm_prompted":
                await emit_to_user(str(user_id), COMMITMENT_CONFIRM_PROMPTED, {
                    "id": str(cand.commitment.id),
                    "channel": channel.value,
                    "confidence": cand.result.match_confidence,
                    "coverage": cand.result.coverage,
                    "reasoning": cand.result.reasoning[:500],
                    "artifactId": artifact_id,
                    "threadId": thread_id,
                })
        except Exception as e:
            logger.warning("completion_emit_failed", error=str(e))


async def scan_outbound_for_completion(
    db: Session,
    *,
    user_id: UUID,
    user_org_domains: List[str],
    message_id: str,
    thread_id: Optional[str],
    subject: str,
    from_address: str,
    recipient_emails: List[str],
    body: str,
    prior_turn: Optional[str],
    capture: CaptureContext,
) -> None:
    """Ch2 entry: judge whether the user's sent email fulfils any open commitment.

    Internal-only sends are skipped per V1 product decision: every recipient
    on the user's org domain. (Spec §Open Dependencies — multi-party
    composition is the right home for those.)

    Caller MUST have already created the EmailProcessed row for this message
    (with kind='sent'). This function may add CommitmentEventLog rows and
    mutate Commitment rows but DOES NOT commit — the caller's outer txn does.
    """
    if not settings.ENABLE_COMPLETION_DETECTION:
        return

    # V1 product decision: skip internal-only sends (every recipient on the user's
    # org domain). If ANY recipient is external, we always run — the external one
    # drives the match. COMPLETION_CH2_INCLUDE_INTERNAL overrides the skip so
    # internal-only replies are classified too (for internal-heavy users).
    external_recipients = [
        r for r in recipient_emails
        if not _is_internal_recipient(r, user_org_domains)
    ]
    if not external_recipients and not settings.COMPLETION_CH2_INCLUDE_INTERNAL:
        logger.debug("ch2_skipped_internal_only", message_id=message_id)
        return

    # Recipients to MATCH commitments against. Normally external-only (the external
    # party drives the match). But when internal completion is enabled we must match
    # against ALL recipients — otherwise an internal-only send (every recipient on the
    # user's org domain) has an empty external list, so any_recipient_matches() below
    # returns None for every commitment and completion silently never fires.
    match_recipients = (
        recipient_emails if settings.COMPLETION_CH2_INCLUDE_INTERNAL else external_recipients
    )

    open_commitments = _open_commitments_for_user(db, user_id)
    if not open_commitments:
        return

    candidates: List[Tuple[Commitment, Optional[str]]] = []
    for c in open_commitments:
        # Skip sentinel/internal commitments — they don't have an external
        # counterparty to match against an outbound recipient.
        if c.counterpartyKind == CounterpartyKind.sentinel:
            continue
        matched = any_recipient_matches(db, c, match_recipients)
        if matched is None:
            continue
        if is_artifact_suppressed(c, message_id, ClosureChannel.outbound_match):
            continue
        candidates.append((c, matched))

    if not candidates:
        return

    # Thread/acceptance scope (spec §User Commitment Detection). When enabled (default):
    # in-thread → accepted+suggested; out-of-thread → accepted only. When disabled, fall
    # back to the legacy soft narrowing (same-thread only if a same-thread candidate exists,
    # recipient-wide otherwise). sourceThreadId/thread_id are raw Gmail thread ids.
    if settings.ENABLE_COMPLETION_THREAD_SCOPING:
        candidates = _scope_candidates_by_location(candidates, thread_id)
        if not candidates:
            return
    elif thread_id:
        _t = thread_id.strip().lower()
        same_thread = [
            (c, m) for (c, m) in candidates
            if c.sourceThreadId and c.sourceThreadId.strip().lower() == _t
        ]
        if same_thread:
            candidates = same_thread

    classified = await _run_classifier_pool(
        candidates,
        email_subject=subject,
        email_from=from_address,
        email_to=", ".join(match_recipients),
        email_body=body,
        prior_turn=prior_turn,
        channel="outbound_match",
        capture=capture,
    )

    classified = _apply_tiebreak(classified)

    decisions: List[Tuple[_Candidate, str, Optional[str]]] = []
    for cand in classified:
        decision, undo_iso = _route_one(
            db, cand,
            channel=ClosureChannel.outbound_match,
            artifact_id=message_id,
            thread_id=thread_id,
        )
        decisions.append((cand, decision, undo_iso))

    # Caller will commit. Defer Socket emits to the caller too so they happen
    # AFTER the commit lands; otherwise the client could refetch and see stale
    # state. The caller awaits this coroutine, so we hand back the decisions
    # via a small in-module queue would be over-engineered — instead the caller
    # calls our emit helper after their commit.
    db.flush()
    # Attach decisions to the db session for the caller to emit. SQLAlchemy
    # has no clean cross-call passing channel; we use a module-level convention
    # via `_pending_emits` cleared by the emit helper.
    _stash_pending_emits(db, user_id, decisions, ClosureChannel.outbound_match,
                         message_id, thread_id)


async def scan_inbound_for_completion(
    db: Session,
    *,
    user_id: UUID,
    message_id: str,
    thread_id: Optional[str],
    subject: str,
    from_address: str,
    to_address: str,
    body: str,
    prior_turn: Optional[str],
    capture: CaptureContext,
    org_domains: Optional[List[str]] = None,
    user_emails: Optional[List[str]] = None,
    user_name: Optional[str] = None,
) -> None:
    """Ch3 entry: judge whether a counterparty's reply implies the user has
    already fulfilled an open commitment ("got the deck, thanks!") — and, with
    ENABLE_COMPLETION_THIRD_PARTY, whether someone else in the same thread delivered
    it for the user (confirm prompt only; see `_route_one`).

    Same caller contract as Ch2: does not commit, defers emits.
    """
    if not settings.ENABLE_COMPLETION_DETECTION:
        return

    sender = _bare_email(from_address)
    if not sender:
        return

    open_commitments = _open_commitments_for_user(db, user_id)
    if not open_commitments:
        return

    me = {e.strip().lower() for e in (user_emails or []) if e}
    third_party_ok = (
        settings.ENABLE_COMPLETION_THIRD_PARTY
        and bool((thread_id or "").strip())
        and sender not in me
        and not _is_automated_sender(sender)
    )
    candidates: List[Tuple[Commitment, Optional[str]]] = []
    third: List[Tuple[Commitment, Optional[str]]] = []
    roles: Dict = {}
    for c in open_commitments:
        if c.counterpartyKind == CounterpartyKind.sentinel:
            continue
        if commitment_matches_party(db, c, sender):
            role = "counterparty"
        elif third_party_ok and _same_thread(c.sourceThreadId, thread_id):
            role = "third_party"   # same thread only; out-of-thread behaviour is unchanged
        else:
            continue
        if is_artifact_suppressed(c, message_id, ClosureChannel.inbound_implicit):
            continue
        roles[c.id] = role
        (third if role == "third_party" else candidates).append((c, sender))
    if third:
        # Bounded Gemini spend per inbound message: newest commitments first.
        third.sort(key=lambda cm: cm[0].createdAt.isoformat() if cm[0].createdAt else "", reverse=True)
        candidates += third[: settings.COMPLETION_THIRD_PARTY_MAX_CANDIDATES]
    identity = None
    if user_name or me:
        primary = (user_emails or [None])[0]
        identity = f"{user_name or ''} <{primary}>".strip() if primary else (user_name or None)

    # Thread/acceptance scope (spec §User Commitment Detection) — Ch3 previously had NONE,
    # so any reply from a counterparty could complete a suggested commitment tracked from an
    # unrelated thread. In-thread → accepted+suggested; out-of-thread → accepted only.
    if settings.ENABLE_COMPLETION_THREAD_SCOPING:
        candidates = _scope_candidates_by_location(candidates, thread_id)

    if not candidates:
        return

    classified = await _run_classifier_pool(
        candidates,
        email_subject=subject,
        email_from=from_address,
        email_to=to_address,
        email_body=body,
        prior_turn=prior_turn,
        channel="inbound_implicit",
        capture=capture,
        roles=roles,
        user_identity=identity,
        org_domains=org_domains,
    )
    # No tiebreak for Ch3 — multiple commitments matching the same sender is
    # legitimate (the same counterparty may owe / be owed many things), and
    # we have no recipient discriminator to disambiguate. Each is judged on
    # its own merits.

    decisions: List[Tuple[_Candidate, str, Optional[str]]] = []
    for cand in classified:
        decision, undo_iso = _route_one(
            db, cand,
            channel=ClosureChannel.inbound_implicit,
            artifact_id=message_id,
            thread_id=thread_id,
        )
        decisions.append((cand, decision, undo_iso))

    db.flush()
    _stash_pending_emits(db, user_id, decisions, ClosureChannel.inbound_implicit,
                         message_id, thread_id)


# In-module queue for routing decisions awaiting Socket.IO emission. Keyed by
# the SQLAlchemy session id so concurrent scans for different users don't
# trample each other. Drained by emit_pending_routing_events() after the
# caller commits its outer transaction.
_pending_emits: dict[int, list] = {}


def _stash_pending_emits(
    db: Session,
    user_id: UUID,
    decisions: List[Tuple[_Candidate, str, Optional[str]]],
    channel: ClosureChannel,
    artifact_id: str,
    thread_id: Optional[str],
) -> None:
    """Append routing decisions to the per-session pending queue.

    The caller will iterate this queue via emit_pending_routing_events()
    after committing. Decoupling like this lets the caller's outer
    transaction commit FIRST, so any client that re-fetches in response to
    a socket event sees the new state instead of a race-condition stale read.
    """
    if not decisions:
        return
    _pending_emits.setdefault(id(db), []).append({
        "user_id": user_id,
        "decisions": decisions,
        "channel": channel,
        "artifact_id": artifact_id,
        "thread_id": thread_id,
    })


async def emit_pending_routing_events(db: Session) -> None:
    """Called by the email scan loop AFTER it commits the outer transaction.

    Drains the per-session emit queue, firing one Socket event per routing
    decision. Safe to call when nothing was stashed (no-op)."""
    batches = _pending_emits.pop(id(db), [])
    for batch in batches:
        await _emit_routing_events(
            user_id=batch["user_id"],
            decisions=batch["decisions"],
            channel=batch["channel"],
            artifact_id=batch["artifact_id"],
            thread_id=batch["thread_id"],
        )
