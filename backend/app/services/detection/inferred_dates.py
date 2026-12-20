"""Inferred-date heuristic ladder.

Spec A — Open Dependencies / Pending Blockers — Counterparty Velocity Profile:
"until shipped, inferred dates use heuristic ladder — internal 'send X' → 2 business
days; external 'send X' → 3 business days; external 'review/loop in/check with' → 7
business days."

Used as a *fallback* when Gate 3 (temporal detection) returns no explicit date AND
the cadence resolver returns no envisioned timeline. This is the lowest tier of date
inference — the resulting commitment is marked dateSource=inferred_T2 with low
confidence on the temporal axis.

This module is intentionally side-effect free. It returns the suggested business-day
offset (or None) given an action description and the actor's internal/external flag.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Tuple

import structlog

from app.models import CounterpartyKind

logger = structlog.get_logger()

# Verb families in the heuristic ladder.
# Order matters — "send" is checked first, then the review/loop-in family.
_SEND_PATTERNS = re.compile(
    r"\b(send|share|forward|deliver|provide|email|attach|submit|push)\b",
    re.IGNORECASE,
)
_REVIEW_PATTERNS = re.compile(
    r"\b(review|loop in|check with|consult|sync with|run by|get sign-?off|approve)\b",
    re.IGNORECASE,
)


def infer_business_days(
    action_description: str,
    counterparty_kind: Optional[CounterpartyKind | str],
) -> Optional[Tuple[int, str]]:
    """Return (business_days, rationale) for the ladder, or None if no match.

    Ladder:
      - internal "send X"               -> 2 bd
      - external "send X"               -> 3 bd
      - external "review/loop in/check" -> 7 bd

    `counterparty_kind` accepts the enum or its string value. Missing or sentinel
    kinds default to "external" (conservative — spec defaults the kind flag to
    external when domain is unknown).
    """
    if not action_description:
        return None

    kind = counterparty_kind.value if hasattr(counterparty_kind, "value") else counterparty_kind
    is_internal = (kind == CounterpartyKind.internal.value)

    if _SEND_PATTERNS.search(action_description):
        days = 2 if is_internal else 3
        return days, f"send-verb / {'internal' if is_internal else 'external'}"

    if not is_internal and _REVIEW_PATTERNS.search(action_description):
        return 7, "review/loop-in / external"

    return None


def add_business_days(start: datetime | date, n: int) -> date:
    """Add `n` business days (Mon-Fri) to a starting date/datetime. Weekends skip."""
    if isinstance(start, datetime):
        cur = start.date()
    else:
        cur = start
    added = 0
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    while remaining > 0:
        cur = cur + timedelta(days=step)
        if cur.weekday() < 5:   # 0=Mon ... 4=Fri
            remaining -= 1
            added += 1
    return cur


def business_days_between(a: datetime | date, b: datetime | date) -> int:
    """Count business days from `a` to `b` (exclusive of a, inclusive of b).

    Returns a non-negative count; if b<a, returns 0. Skips weekends only — does not
    consider holidays (deliberately simple; v1.5+ can layer per-account holiday calendars).
    """
    if isinstance(a, datetime):
        a = a.date()
    if isinstance(b, datetime):
        b = b.date()
    if b <= a:
        return 0
    count = 0
    cur = a
    while cur < b:
        cur = cur + timedelta(days=1)
        if cur.weekday() < 5:
            count += 1
    return count


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
