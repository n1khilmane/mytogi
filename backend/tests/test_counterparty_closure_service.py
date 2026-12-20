"""Counterparty Commitment Completion Detection — closure service (Spec 4).

Mirrors test_completion_service: exercises the routing + state-transition logic against
SQLAlchemy mocks (no DB). Integration coverage of real writes is e2e.
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.models import ClosureChannel, ClosureReason, CommitmentStatus
from app.services.detection import counterparty_closure_service as ccs


def _mk_db():
    db = MagicMock()
    # undo_counterparty_cascade does db.query(...).filter(...).all() — return [].
    db.query.return_value.filter.return_value.all.return_value = []
    return db


def _mk_record(**kw):
    r = MagicMock()
    r.id = uuid.uuid4()
    r.userId = uuid.uuid4()
    r.primaryContextId = uuid.uuid4()
    r.status = CommitmentStatus.detected
    r.completedAt = None
    r.priorUndoCount = 0
    r.closureArtifactId = None
    r.closureChannel = None
    r.closureSuppressed = None
    r.acceptedAt = None
    r.closureEngagementState = None
    for k, v in kw.items():
        setattr(r, k, v)
    return r


HIGH = 0.85


class TestRouteFulfillment:
    def test_no_evidence_is_no_change(self):
        db, rec = _mk_db(), _mk_record()
        out = ccs.route_fulfillment_decision(
            db, record=rec, confidence=0.99, fulfilling_evidence=None,
            reasoning="x", artifact_id="msg1", triggering_event_id=uuid.uuid4(),
            high_threshold=HIGH,
        )
        assert out == "no_change_no_evidence"
        assert rec.status == CommitmentStatus.detected  # untouched

    def test_high_confidence_auto_closes(self):
        db, rec = _mk_db(), _mk_record()
        out = ccs.route_fulfillment_decision(
            db, record=rec, confidence=0.93, fulfilling_evidence="here is the deck",
            reasoning="x", artifact_id="msg1", triggering_event_id=uuid.uuid4(),
            high_threshold=HIGH,
        )
        assert out == "auto_closed"
        assert rec.status == CommitmentStatus.completed
        assert rec.closureChannel == ClosureChannel.inbound_signal_match.value
        assert rec.closureReason == ClosureReason.inbound_signal_match.value

    def test_low_confidence_becomes_pending_review(self):
        db, rec = _mk_db(), _mk_record()
        out = ccs.route_fulfillment_decision(
            db, record=rec, confidence=0.70, fulfilling_evidence="maybe done",
            reasoning="x", artifact_id="msg1", triggering_event_id=uuid.uuid4(),
            high_threshold=HIGH,
        )
        assert out == "closure_pending_review"
        assert rec.status == CommitmentStatus.closure_pending_review

    def test_prior_undo_forces_low(self):
        # High confidence but a prior undo forces the next closure to low → pending review.
        db, rec = _mk_db(), _mk_record(priorUndoCount=1)
        out = ccs.route_fulfillment_decision(
            db, record=rec, confidence=0.99, fulfilling_evidence="clearly done",
            reasoning="x", artifact_id="msg1", triggering_event_id=uuid.uuid4(),
            high_threshold=HIGH,
        )
        assert out == "closure_pending_review"
        assert rec.status == CommitmentStatus.closure_pending_review


class TestSuggestionLifecycle:
    def test_confirm_requires_pending_review(self):
        db, rec = _mk_db(), _mk_record(status=CommitmentStatus.detected)
        with pytest.raises(ValueError):
            ccs.confirm_counterparty_closure(db, record=rec, actor="u@x.com")

    def test_confirm_closes(self):
        db, rec = _mk_db(), _mk_record(status=CommitmentStatus.closure_pending_review)
        status, _ = ccs.confirm_counterparty_closure(db, record=rec, actor="u@x.com")
        assert status == CommitmentStatus.completed
        assert rec.status == CommitmentStatus.completed

    def test_dismiss_restores_current(self):
        db, rec = _mk_db(), _mk_record(status=CommitmentStatus.closure_pending_review)
        restored = ccs.dismiss_counterparty_suggestion(db, record=rec, actor="u@x.com")
        assert restored == CommitmentStatus.detected
        assert rec.status == CommitmentStatus.detected


class TestReopen:
    def test_reopen_rejects_outside_window(self):
        # Not completed → not within window → ValueError.
        db, rec = _mk_db(), _mk_record(status=CommitmentStatus.detected, completedAt=None)
        with pytest.raises(ValueError):
            ccs.reopen_counterparty_closure(db, record=rec, actor="u@x.com")

    def test_reopen_increments_prior_undo_and_restores(self):
        db = _mk_db()
        rec = _mk_record(
            status=CommitmentStatus.completed,
            completedAt=datetime.now(timezone.utc),
            closureChannel=ClosureChannel.inbound_signal_match.value,
            closureArtifactId="msg1",
            priorUndoCount=0,
        )
        restored = ccs.reopen_counterparty_closure(db, record=rec, actor="u@x.com", mode="reject")
        assert restored == CommitmentStatus.detected
        assert rec.priorUndoCount == 1
        assert rec.status == CommitmentStatus.detected


class TestChannel1Dismiss:
    def test_dismiss_dependency_sets_reason(self):
        db, rec = _mk_db(), _mk_record()
        status = ccs.dismiss_dependency(db, record=rec, actor="u@x.com")
        assert status == CommitmentStatus.dismissed
        assert rec.closureReason == ClosureReason.user_dismissed.value
        assert rec.closureChannel == ClosureChannel.user_action.value
