"""Deterministic trajectory drift + lineage bump (Prioritization v9 §4 + §8)."""
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.services.intelligence.counterparty_decay import (
    apply_lineage_bump,
    drift_trajectory,
    lineage_bump_for,
)

_NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


class TestCombinedDecayCap:
    def test_bumps_cap_and_clamp_to_ten(self):
        # 40 calendar days back ≈ 28 business days → bd_bump caps at 10.
        # 10 failed nudges → 50, caps at 15. base 5 + 10 + 15 = 30 → clamp to 10.
        r = drift_trajectory(
            cached_trajectory=5,
            last_scored_at=_NOW - timedelta(days=40),
            failed_nudge_count=10,
            now=_NOW,
        )
        assert r.business_day_bump == settings.TRAJECTORY_DRIFT_MAX_BUSINESS_DAY_BUMP
        assert r.nudge_bump == settings.TRAJECTORY_DRIFT_MAX_NUDGE_BUMP
        assert r.drifted_trajectory == 10  # clamped to the 1-10 range

    def test_combined_addition_is_at_most_25(self):
        # The two decay additions together add at most +25 before clamping (v9 §4).
        assert (
            settings.TRAJECTORY_DRIFT_MAX_BUSINESS_DAY_BUMP
            + settings.TRAJECTORY_DRIFT_MAX_NUDGE_BUMP
        ) == 25

    def test_no_signals_keeps_baseline(self):
        r = drift_trajectory(
            cached_trajectory=3, last_scored_at=None, failed_nudge_count=0, now=_NOW,
        )
        assert r.drifted_trajectory == 3

    def test_none_trajectory_defaults_to_five(self):
        r = drift_trajectory(
            cached_trajectory=None, last_scored_at=None, failed_nudge_count=0, now=_NOW,
        )
        assert r.drifted_trajectory == 5

    def test_nudge_only_drift(self):
        r = drift_trajectory(
            cached_trajectory=2, last_scored_at=None, failed_nudge_count=1, now=_NOW,
        )
        # +5 for one failed nudge → 2 + 5 = 7.
        assert r.nudge_bump == 5
        assert r.drifted_trajectory == 7


class TestLineageBump:
    def test_successor_gets_plus_two(self):
        assert lineage_bump_for(2) == 2
        assert lineage_bump_for(1) == 2

    def test_original_record_no_bump(self):
        assert lineage_bump_for(0) == 0
        assert lineage_bump_for(None) == 0

    def test_apply_clamps_to_ten(self):
        assert apply_lineage_bump(7, 2) == 9
        assert apply_lineage_bump(9, 2) == 10  # clamp at max
        assert apply_lineage_bump(5, 0) == 5
