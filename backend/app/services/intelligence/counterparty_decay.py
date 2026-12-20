"""Deterministic trajectory drift (Prioritization v8 §4).

Between LLM re-scoring calls, the dashboard renders a continuously-updated trajectory
that drifts based on two deterministic signals:

  +1 per business day past last scoring call (cap at 10 — saturates at "past required date")
  +5 per failed nudge (cap +15 across all failures)

Drift is applied at dashboard render time AND when seeding the LLM at re-score time
(so the model sees the deteriorated trajectory and reacts).

No LLM calls. No DB writes. Pure functions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from app.config import settings
from app.services.detection.inferred_dates import business_days_between, utc_now

TRAJECTORY_MIN = 1
TRAJECTORY_MAX = 10

# Penalty weight > trajectory weight (downside certainty > movement).
PENALTY_WEIGHT = 0.55
TRAJECTORY_WEIGHT = 0.45


def compute_composite(penalty: int, trajectory: int) -> float:
    """Composite score: ((Penalty × 0.55) + (Trajectory × 0.45)) × 10, range 10-100."""
    raw = (penalty * PENALTY_WEIGHT + trajectory * TRAJECTORY_WEIGHT) * 10
    return round(max(10.0, min(100.0, raw)), 1)

# Prioritization v9 §8 — a successor (reshape) record starts with a +2 lineage trajectory
# bump, capped at +2 total regardless of how many successor generations occur on the chain.
LINEAGE_TRAJECTORY_BUMP = 2


def lineage_bump_for(lineage_generation: Optional[int]) -> int:
    """Return the lineage trajectory bump for a record (Prioritization v9 §8).

    +2 for any successor (lineageGeneration > 0), else 0. Flat (not per-generation) so
    the cap is +2 total. The cadence-window reset that zeroes the bump — when the
    triggering counterparty response arrived within the user's cadence window — is
    applied at spawn time by leaving lineageGeneration at 0 (future refinement: the
    spawner currently always marks successors, so the bump always applies)."""
    return LINEAGE_TRAJECTORY_BUMP if (lineage_generation or 0) > 0 else 0


def apply_lineage_bump(trajectory: int, lineage_generation: Optional[int]) -> int:
    """Add the lineage bump to a trajectory subscore, clamped to the 1-10 range."""
    bumped = trajectory + lineage_bump_for(lineage_generation)
    return max(TRAJECTORY_MIN, min(TRAJECTORY_MAX, bumped))


@dataclass
class DriftResult:
    drifted_trajectory: int
    business_day_bump: int     # capped per config
    nudge_bump: int            # capped per config
    business_days_since_scored: int


def drift_trajectory(
    cached_trajectory: Optional[int],
    last_scored_at: Optional[datetime],
    failed_nudge_count: int,
    *,
    now: Optional[datetime] = None,
) -> DriftResult:
    """Apply deterministic drift to a cached trajectory subscore.

    Args:
        cached_trajectory: 1-10, or None (returns no-drift baseline).
        last_scored_at: when the LLM scorer last ran. None → no time-based bump.
        failed_nudge_count: number of nudges that failed to elicit a response.
        now: testing override; defaults to UTC now.
    """
    now_dt = (now or utc_now())
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    base = cached_trajectory if cached_trajectory is not None else 5

    # Business-day bump (per spec: +1/bd cap 10).
    if last_scored_at is not None:
        if last_scored_at.tzinfo is None:
            last_scored_at = last_scored_at.replace(tzinfo=timezone.utc)
        bd_since = business_days_between(last_scored_at, now_dt)
    else:
        bd_since = 0
    bd_bump = min(bd_since, settings.TRAJECTORY_DRIFT_MAX_BUSINESS_DAY_BUMP)

    # Nudge bump (+5 per failure, cap +15 total).
    nudge_bump = min(
        failed_nudge_count * settings.TRAJECTORY_NUDGE_PER_FAILURE_BUMP,
        settings.TRAJECTORY_DRIFT_MAX_NUDGE_BUMP,
    )

    drifted_raw = base + bd_bump + nudge_bump
    drifted = max(TRAJECTORY_MIN, min(TRAJECTORY_MAX, drifted_raw))

    return DriftResult(
        drifted_trajectory=drifted,
        business_day_bump=bd_bump,
        nudge_bump=nudge_bump,
        business_days_since_scored=bd_since,
    )


def drift_composite(
    cached_penalty: Optional[int],
    cached_trajectory: Optional[int],
    last_scored_at: Optional[datetime],
    failed_nudge_count: int,
    *,
    now: Optional[datetime] = None,
) -> tuple[float, DriftResult]:
    """Compute the drifted composite score (penalty fixed, trajectory drifted).

    Returns (composite, drift_result). Composite is float in [10, 100].
    """
    drift = drift_trajectory(cached_trajectory, last_scored_at, failed_nudge_count, now=now)
    penalty = cached_penalty if cached_penalty is not None else 5
    composite = compute_composite(penalty, drift.drifted_trajectory)
    return composite, drift
