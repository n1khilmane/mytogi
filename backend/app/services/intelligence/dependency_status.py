"""Dependency status predicates (Spec 2 system-of-record + Feedback Signal Standards).

The Counterparty Commitment Detection spec is the system of record for dependency
status. Its schema — `current` / `closure_pending_review` / `stale_pending_validation`
/ `closed` — maps onto the shared `CommitmentStatus` enum used by counterparty records
(outputClass=counterparty_commitment):

    current  -> detected | pending          (open, eligible for follow-up)
    closed   -> completed | dismissed        (terminal)
    closure_pending_review                   (holding — low closure_confidence, Spec 4)
    stale_pending_validation                 (holding — staleness, Spec 5)

Both holding statuses are non-current and non-closed and are INELIGIBLE for follow-up.
When both could apply, precedence is closure_pending_review > stale_pending_validation
(a pending closure suppresses a staleness prompt).

This module is the single source of truth for those predicates so the detection,
completion, prioritization and follow-up specs stay coherent and don't re-derive the
mapping inline.
"""
from __future__ import annotations

from app.models import Commitment, CommitmentStatus

# "current" — open dependency eligible for follow-up drafting.
CURRENT_STATUSES = frozenset({CommitmentStatus.detected, CommitmentStatus.pending})
# Holding statuses — open but NOT eligible for follow-up.
HOLDING_STATUSES = frozenset({
    CommitmentStatus.closure_pending_review,
    CommitmentStatus.stale_pending_validation,
})
# Terminal.
CLOSED_STATUSES = frozenset({CommitmentStatus.completed, CommitmentStatus.dismissed})


def _status(obj) -> CommitmentStatus | None:
    """Accept a Commitment or a raw status; return the enum (or None)."""
    if isinstance(obj, Commitment):
        return obj.status
    if isinstance(obj, CommitmentStatus):
        return obj
    if isinstance(obj, str):
        try:
            return CommitmentStatus(obj)
        except ValueError:
            return None
    return None


def is_current(obj) -> bool:
    """True if the dependency is open ('current' in spec terms)."""
    return _status(obj) in CURRENT_STATUSES


def is_holding(obj) -> bool:
    """True if the dependency is in a holding status (closure_pending_review or
    stale_pending_validation) — open but ineligible for follow-up."""
    return _status(obj) in HOLDING_STATUSES


def is_closed(obj) -> bool:
    """True if the dependency is terminally closed."""
    return _status(obj) in CLOSED_STATUSES


def is_eligible_for_followup(obj) -> bool:
    """True only for 'current' dependencies. Any non-current status (holding or
    closed) is ineligible — Follow-up Execution treats holding states as held."""
    return is_current(obj)


def holding_precedence(*statuses: CommitmentStatus) -> CommitmentStatus | None:
    """Given holding statuses that could simultaneously apply, return the winner.
    closure_pending_review takes precedence over stale_pending_validation."""
    present = {s for s in statuses if s in HOLDING_STATUSES}
    if CommitmentStatus.closure_pending_review in present:
        return CommitmentStatus.closure_pending_review
    if CommitmentStatus.stale_pending_validation in present:
        return CommitmentStatus.stale_pending_validation
    return None
