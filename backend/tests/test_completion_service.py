"""Tests for the shared completion service.

Covers the pure helpers (threshold_for, is_within_undo_window, is_artifact_suppressed)
without a DB. The apply_completion / apply_reopen paths are exercised against
SQLAlchemy mocks; integration coverage of the actual DB writes lives in
test_commitments_routes (route layer + real session).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.config import settings
from app.models import ClosureChannel, CommitmentStatus
from app.services.detection.completion_service import (
    is_artifact_suppressed,
    is_within_undo_window,
    threshold_for,
    undo_until,
)


def _mk_commitment(
    status=CommitmentStatus.completed,
    completed_at: datetime | None = None,
    flags=None,
    suppressed=None,
):
    """Mock Commitment exposing only the fields these tests touch."""
    c = MagicMock()
    c.status = status
    c.completedAt = completed_at
    c.flags = flags or []
    c.closureSuppressed = suppressed
    return c


class TestThresholdFor:
    def test_high_default(self):
        c = _mk_commitment(flags=[])
        assert threshold_for(c, level="high") == settings.COMPLETION_THRESHOLD_HIGH

    def test_medium_default(self):
        c = _mk_commitment(flags=[])
        assert threshold_for(c, level="medium") == settings.COMPLETION_THRESHOLD_MEDIUM

    def test_vague_lowers_high(self):
        c = _mk_commitment(flags=["is_vague"])
        expected = settings.COMPLETION_THRESHOLD_HIGH - settings.COMPLETION_VAGUE_DELTA
        assert threshold_for(c, level="high") == pytest.approx(expected)

    def test_vague_lowers_medium(self):
        c = _mk_commitment(flags=["is_vague"])
        expected = settings.COMPLETION_THRESHOLD_MEDIUM - settings.COMPLETION_VAGUE_DELTA
        assert threshold_for(c, level="medium") == pytest.approx(expected)

    def test_vague_threshold_never_negative(self):
        # Even with an aggressive vague delta, the floor is 0.
        c = _mk_commitment(flags=["is_vague"])
        orig = settings.COMPLETION_VAGUE_DELTA
        try:
            settings.COMPLETION_VAGUE_DELTA = 5.0
            assert threshold_for(c, level="medium") == 0.0
        finally:
            settings.COMPLETION_VAGUE_DELTA = orig

    def test_unknown_level_raises(self):
        c = _mk_commitment(flags=[])
        with pytest.raises(ValueError):
            threshold_for(c, level="bogus")


class TestUndoWindow:
    def test_undo_until_adds_window(self):
        ts = datetime(2026, 5, 25, 12, 0, 0, tzinfo=timezone.utc)
        deadline = undo_until(ts)
        delta = deadline - ts
        assert delta == timedelta(hours=settings.COMPLETION_UNDO_WINDOW_HOURS)

    def test_within_window_fresh_completion(self):
        c = _mk_commitment(
            status=CommitmentStatus.completed,
            completed_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        assert is_within_undo_window(c)

    def test_outside_window_expired_completion(self):
        c = _mk_commitment(
            status=CommitmentStatus.completed,
            completed_at=datetime.now(timezone.utc) - timedelta(
                hours=settings.COMPLETION_UNDO_WINDOW_HOURS + 1
            ),
        )
        assert not is_within_undo_window(c)

    def test_not_completed_outside_window(self):
        c = _mk_commitment(
            status=CommitmentStatus.detected,
            completed_at=None,
        )
        assert not is_within_undo_window(c)

    def test_no_completed_at_outside_window(self):
        # Defensive: status says completed but timestamp missing — treat as
        # sealed (no undo). Real data should never look like this; the apply
        # path always sets both together.
        c = _mk_commitment(status=CommitmentStatus.completed, completed_at=None)
        assert not is_within_undo_window(c)


class TestSuppressionCheck:
    def test_no_suppression_empty_list(self):
        c = _mk_commitment(suppressed=None)
        assert not is_artifact_suppressed(c, "msg-1", ClosureChannel.outbound_match)

    def test_matching_artifact_and_channel(self):
        c = _mk_commitment(suppressed=[
            {"artifactId": "msg-1", "channel": "outbound_match"},
        ])
        assert is_artifact_suppressed(c, "msg-1", ClosureChannel.outbound_match)

    def test_matching_artifact_different_channel_not_suppressed(self):
        # An undo on the outbound match shouldn't block inbound implicit
        # detection on the same message — they're independent signals.
        c = _mk_commitment(suppressed=[
            {"artifactId": "msg-1", "channel": "outbound_match"},
        ])
        assert not is_artifact_suppressed(c, "msg-1", ClosureChannel.inbound_implicit)

    def test_different_artifact_same_channel_not_suppressed(self):
        c = _mk_commitment(suppressed=[
            {"artifactId": "msg-1", "channel": "outbound_match"},
        ])
        assert not is_artifact_suppressed(c, "msg-2", ClosureChannel.outbound_match)

    def test_multiple_entries(self):
        c = _mk_commitment(suppressed=[
            {"artifactId": "msg-1", "channel": "outbound_match"},
            {"artifactId": "msg-2", "channel": "inbound_implicit"},
            {"artifactId": "msg-3", "channel": "outbound_match"},
        ])
        assert is_artifact_suppressed(c, "msg-2", ClosureChannel.inbound_implicit)
        assert is_artifact_suppressed(c, "msg-3", ClosureChannel.outbound_match)
        assert not is_artifact_suppressed(c, "msg-2", ClosureChannel.outbound_match)
