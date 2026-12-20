"""Envisioned-timeline computer (Prioritization v8 §3).

Three tiers:
  T1 — Explicit signal in the source message (user-set outcome date OR counterparty's
       stated timeline). Persisted as `commitments.dateSource = 'explicit'`.
  T2 — Cadence-resolved: `last_handoff_date + cadenceDays` business days, where
       cadenceDays comes from cadence_resolver.resolve_cadence.
  T3 — Prompt the user. Last resort. We never block scoring on T3; we always have
       a T2 fallback so trajectory is computable. The UI surfaces a "set deadline"
       prompt for T3 items.

Returns an EnvisionedTimeline dataclass — the computed target date, the source
tier, and the cadence resolution used (so the dashboard can render confidence
visuals on the date).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from app.models import Commitment, Context
from app.services.detection.inferred_dates import (
    add_business_days,
    business_days_between,
    utc_now,
)
from app.services.intelligence.cadence_resolver import (
    CadenceResolution,
    resolve_cadence,
)

logger = structlog.get_logger()


@dataclass
class EnvisionedTimeline:
    target_date: Optional[date]
    source: str              # T1_explicit | T2_user_override | T2_system_default | T3_prompt
    cadence: Optional[CadenceResolution] = None
    business_days_remaining: Optional[int] = None
    business_days_overdue: Optional[int] = None
    confidence: str = "high"  # high | medium | low — drives ConfidenceDateBadge styling


def _extract_explicit_target(commitment: Commitment) -> Optional[date]:
    """Pull an explicit target date off the commitment, if any."""
    deadlines = commitment.deadlines or {}
    for key in ("explicit_deadline", "implied_deadline", "inferred_deadline"):
        val = deadlines.get(key)
        if val:
            try:
                # Accept both date and ISO datetime
                if isinstance(val, str):
                    if "T" in val:
                        return datetime.fromisoformat(val.replace("Z", "+00:00")).date()
                    return date.fromisoformat(val)
            except (ValueError, TypeError):
                continue
    return None


def _last_handoff_date(commitment: Commitment) -> date:
    """Best estimate of when the user last handed off to the counterparty.

    For v1: use commitment.createdAt (when the record was detected). This matches
    spec intent — the dependency started ticking when we became aware of it.
    Future: replace with the user's last outbound on the thread.
    """
    base = commitment.createdAt or datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base.date()


def compute_envisioned_timeline(
    db: Session,
    commitment: Commitment,
    context: Optional[Context],
    *,
    now: Optional[datetime] = None,
) -> EnvisionedTimeline:
    """Resolve a commitment's envisioned target date.

    Algorithm:
      1. If `commitment.dateSource == 'explicit'` (or `commitment.deadlines.explicit_deadline`),
         return T1 with that date and confidence=high.
      2. Otherwise resolve cadence via cadence_resolver and project from last handoff.
         Confidence = high if scope=user-override on account/context, medium for
         user-type default, low for system default.
      3. If commitment.dateSource == 'user_T3', return T3 (user explicitly skipped).

    Always returns a usable timeline — never None — so trajectory is always computable.
    """
    now_dt = (now or utc_now()).astimezone(timezone.utc)
    today = now_dt.date()

    # T1 — explicit
    explicit = _extract_explicit_target(commitment)
    if explicit is not None:
        bd_remaining = business_days_between(today, explicit) if explicit > today else 0
        bd_overdue = business_days_between(explicit, today) if explicit < today else 0
        return EnvisionedTimeline(
            target_date=explicit,
            source="T1_explicit",
            business_days_remaining=bd_remaining if explicit >= today else 0,
            business_days_overdue=bd_overdue,
            confidence="high",
        )

    # T3 — user explicitly skipped (UI prompted "Set deadline" and user dismissed)
    if commitment.dateSource == "user_T3":
        return EnvisionedTimeline(
            target_date=None,
            source="T3_prompt",
            confidence="low",
        )

    # T2 — cadence-resolved
    cadence = resolve_cadence(
        db,
        user_id=commitment.userId,
        context=context,
        account_id=context.accountId if context else None,
        context_type=context.type.value if (context and context.type) else None,
    )
    handoff = _last_handoff_date(commitment)
    target = add_business_days(handoff, cadence.cadence_days)

    if cadence.source == "T2_user_override":
        confidence = "high"
    elif cadence.source == "T2_system_default":
        confidence = "low"
    else:
        confidence = "medium"

    bd_remaining = business_days_between(today, target) if target > today else 0
    bd_overdue = business_days_between(target, today) if target < today else 0
    return EnvisionedTimeline(
        target_date=target,
        source=cadence.source,
        cadence=cadence,
        business_days_remaining=bd_remaining,
        business_days_overdue=bd_overdue,
        confidence=confidence,
    )
