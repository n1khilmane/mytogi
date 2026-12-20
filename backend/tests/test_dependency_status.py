"""Dependency status predicates (Spec 2 system-of-record + Feedback Signal Standards)."""
from app.models import CommitmentStatus as S
from app.services.intelligence.dependency_status import (
    holding_precedence,
    is_closed,
    is_current,
    is_eligible_for_followup,
    is_holding,
)


class TestPredicates:
    def test_current_is_detected_or_pending(self):
        assert is_current(S.detected)
        assert is_current(S.pending)
        assert not is_current(S.closure_pending_review)
        assert not is_current(S.stale_pending_validation)
        assert not is_current(S.completed)

    def test_holding(self):
        assert is_holding(S.closure_pending_review)
        assert is_holding(S.stale_pending_validation)
        assert not is_holding(S.detected)
        assert not is_holding(S.completed)

    def test_closed(self):
        assert is_closed(S.completed)
        assert is_closed(S.dismissed)
        assert not is_closed(S.detected)
        assert not is_closed(S.closure_pending_review)

    def test_only_current_is_eligible_for_followup(self):
        assert is_eligible_for_followup(S.pending)
        assert is_eligible_for_followup(S.detected)
        # Holding states are ineligible — Follow-up Execution treats them as held.
        assert not is_eligible_for_followup(S.closure_pending_review)
        assert not is_eligible_for_followup(S.stale_pending_validation)
        assert not is_eligible_for_followup(S.completed)

    def test_accepts_raw_strings(self):
        assert is_current("detected")
        assert is_holding("closure_pending_review")
        # Unknown strings resolve to None → not current / not holding.
        assert not is_current("bogus_status")
        assert not is_holding("bogus_status")


class TestPrecedence:
    def test_closure_pending_review_wins(self):
        assert holding_precedence(
            S.closure_pending_review, S.stale_pending_validation
        ) == S.closure_pending_review

    def test_single_stale(self):
        assert holding_precedence(S.stale_pending_validation) == S.stale_pending_validation

    def test_non_holding_is_none(self):
        assert holding_precedence(S.detected, S.completed) is None
