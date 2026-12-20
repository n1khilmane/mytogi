"""API tests for /api/counterparty-closure (Spec 4 — Counterparty Commitment Completion
Detection). Exercises the HTTP boundary on top of
app/services/detection/counterparty_closure_service.py, which already has mock-based unit
coverage in tests/test_counterparty_closure_service.py — here we assert the actual DB rows
the routes + service write (status, closure* columns, SuggestionFeedback, context cascade).

Only the endpoints named in the task are covered: pending, confirm, dismiss-suggestion,
reopen (undo + reject, in/out of the undo window), dismiss, context/complete, context/undo.
ball-transfer / date-override / ack-fulfilled are out of scope.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


def _now():
    return datetime.now(timezone.utc)


class TestPending:
    def test_returns_suggestions_and_recently_closed_excludes_stale(self, client, db_session, test_user):
        from app.models import ClosureChannel, CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        suggestion = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.closure_pending_review, closureDetectionAt=_now(),
            title="Waiting on Acme deck",
        )
        closed_recent = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, completedAt=_now(),
            closureChannel=ClosureChannel.inbound_signal_match.value,
            title="Recently closed",
        )
        closed_old = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, completedAt=_now() - timedelta(hours=25),
            closureChannel=ClosureChannel.inbound_signal_match.value,
            title="Closed outside undo window",
        )
        unrelated = make_commitment(db_session, test_user, title="Plain user commitment")
        db_session.commit()

        response = client.get("/api/counterparty-closure/pending", headers=auth_headers(test_user))
        assert response.status_code == 200
        body = response.json()
        suggestion_ids = {s["id"] for s in body["suggestions"]}
        closed_ids = {c["id"] for c in body["recently_closed"]}
        assert str(suggestion.id) in suggestion_ids
        assert str(closed_recent.id) in closed_ids
        assert str(closed_old.id) not in closed_ids
        assert str(unrelated.id) not in (suggestion_ids | closed_ids)

    def test_requires_authentication(self, client):
        response = client.get("/api/counterparty-closure/pending")
        assert response.status_code in (401, 403)


class TestConfirm:
    def test_confirm_closes_and_records_feedback(self, client, db_session, test_user):
        from app.models import (
            ClosureChannel,
            ClosureEngagementState,
            CommitmentStatus,
            FeedbackType,
            OutputClass,
            SuggestionFeedback,
        )
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.closure_pending_review, closureConfidence=0.4,
            closureDetectionAt=_now(),
        )
        db_session.commit()

        response = client.post(f"/api/counterparty-closure/{rec.id}/confirm", headers=auth_headers(test_user))
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "completed"
        assert body["undo_until"]

        db_session.refresh(rec)
        assert rec.status == CommitmentStatus.completed
        assert rec.closureChannel == ClosureChannel.inbound_signal_match.value
        assert rec.closureEngagementState == ClosureEngagementState.pending.value

        # NOTE (product quirk): a /confirm call writes TWO SuggestionFeedback rows for the
        # same commitment — apply_counterparty_fulfillment_close() unconditionally seeds one
        # via _seed_closure_feedback(reason_category="auto_closed"), even though this closure
        # was user-confirmed, not auto-closed; the route then adds its own
        # (reason_category="closure_confirmed"). Asserting both here rather than .one().
        feedback_rows = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == rec.id,
        ).all()
        assert len(feedback_rows) == 2
        assert all(f.pipeline == "closure_v1" and f.feedbackType == FeedbackType.confirm for f in feedback_rows)
        reason_categories = {f.reasonCategory for f in feedback_rows}
        assert reason_categories == {"auto_closed", "closure_confirmed"}

    def test_confirm_wrong_status_400(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()

        response = client.post(f"/api/counterparty-closure/{rec.id}/confirm", headers=auth_headers(test_user))
        assert response.status_code == 400

    def test_confirm_wrong_user_404(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment, make_user

        other = make_user(db_session, email="other-user@example.com")
        rec = make_commitment(
            db_session, other, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.closure_pending_review,
        )
        db_session.commit()

        response = client.post(f"/api/counterparty-closure/{rec.id}/confirm", headers=auth_headers(test_user))
        assert response.status_code == 404

    def test_confirm_unknown_id_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(f"/api/counterparty-closure/{uuid4()}/confirm", headers=auth_headers(test_user))
        assert response.status_code == 404


class TestDismissSuggestion:
    def test_dismiss_suggestion_restores_detected(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.closure_pending_review, closureConfidence=0.3,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/{rec.id}/dismiss-suggestion",
            headers=auth_headers(test_user),
            json={"reason_category": "not_actually_closed"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "detected"

        db_session.refresh(rec)
        assert rec.status == CommitmentStatus.detected
        assert rec.closureConfidence is None
        assert rec.closureEngagementState is None

    def test_dismiss_suggestion_wrong_status_400(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/{rec.id}/dismiss-suggestion", headers=auth_headers(test_user),
        )
        assert response.status_code == 400


class TestReopen:
    def test_undo_within_window_restores_and_bumps_prior_undo(self, client, db_session, test_user):
        from app.models import ClosureChannel, ClosureEngagementState, CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, completedAt=_now(),
            closureChannel=ClosureChannel.inbound_signal_match.value,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/{rec.id}/reopen",
            headers=auth_headers(test_user), json={"mode": "undo"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "detected"

        db_session.refresh(rec)
        assert rec.status == CommitmentStatus.detected
        assert rec.completedAt is None
        assert rec.priorUndoCount == 1
        assert rec.closureEngagementState == ClosureEngagementState.undone.value

    def test_reopen_outside_window_400(self, client, db_session, test_user):
        from app.models import ClosureChannel, CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, completedAt=_now() - timedelta(hours=25),
            closureChannel=ClosureChannel.inbound_signal_match.value,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/{rec.id}/reopen",
            headers=auth_headers(test_user), json={"mode": "undo"},
        )
        assert response.status_code == 400

        db_session.refresh(rec)
        assert rec.status == CommitmentStatus.completed  # untouched

    def test_reject_mode_marks_rejected_engagement(self, client, db_session, test_user):
        from app.models import ClosureChannel, ClosureEngagementState, CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, completedAt=_now(),
            closureChannel=ClosureChannel.inbound_signal_match.value,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/{rec.id}/reopen",
            headers=auth_headers(test_user), json={"mode": "reject", "reason": "not_actually_closed"},
        )
        assert response.status_code == 200

        db_session.refresh(rec)
        assert rec.closureEngagementState == ClosureEngagementState.rejected.value
        assert rec.priorUndoCount == 1


class TestDismissDependency:
    def test_dismiss_closes_dependency(self, client, db_session, test_user):
        from app.models import ClosureChannel, ClosureReason, CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        rec = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()

        response = client.post(f"/api/counterparty-closure/{rec.id}/dismiss", headers=auth_headers(test_user))
        assert response.status_code == 200
        assert response.json()["status"] == "dismissed"

        db_session.refresh(rec)
        assert rec.status == CommitmentStatus.dismissed
        assert rec.closureChannel == ClosureChannel.user_action.value
        assert rec.closureReason == ClosureReason.user_dismissed.value
        assert rec.dismissedAt is not None

    def test_dismiss_not_found_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(f"/api/counterparty-closure/{uuid4()}/dismiss", headers=auth_headers(test_user))
        assert response.status_code == 404


class TestContextCascade:
    def test_complete_cascades_open_records_and_closes_context(self, client, db_session, test_user):
        from app.models import CommitmentStatus, ContextActiveState, OutputClass
        from tests.factories import auth_headers, make_commitment, make_context

        ctx = make_context(db_session, test_user, name="Acme Renewal")
        dep = make_commitment(
            db_session, test_user, context=ctx, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        user_task = make_commitment(
            db_session, test_user, context=ctx, output_class=OutputClass.user_commitment,
            status=CommitmentStatus.pending, acceptedAt=_now(),
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/context/{ctx.id}/complete", headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        body = response.json()
        assert str(dep.id) in body["closed_dependencies"]
        assert str(user_task.id) in body["closed_user_commitments"]

        db_session.refresh(ctx)
        db_session.refresh(dep)
        db_session.refresh(user_task)
        assert ctx.activeState == ContextActiveState.closed.value
        assert dep.status == CommitmentStatus.completed
        assert user_task.status == CommitmentStatus.completed

    def test_complete_not_found_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/counterparty-closure/context/{uuid4()}/complete", headers=auth_headers(test_user),
        )
        assert response.status_code == 404

    def test_undo_reopens_cascade_within_window(self, client, db_session, test_user):
        from app.models import CommitmentStatus, ContextActiveState, OutputClass
        from tests.factories import auth_headers, make_commitment, make_context

        ctx = make_context(db_session, test_user, name="Acme Renewal")
        dep = make_commitment(
            db_session, test_user, context=ctx, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()

        complete = client.post(
            f"/api/counterparty-closure/context/{ctx.id}/complete", headers=auth_headers(test_user),
        )
        assert complete.status_code == 200

        response = client.post(
            f"/api/counterparty-closure/context/{ctx.id}/undo", headers=auth_headers(test_user), json={},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["reopened"] == 1
        assert body["active_state"] == ContextActiveState.active.value

        db_session.refresh(dep)
        assert dep.status == CommitmentStatus.detected
        assert dep.completedAt is None

    def test_undo_no_op_outside_window_still_reactivates_context(self, client, db_session, test_user):
        """NOTE (possible product quirk): undo_context_completion() unconditionally sets
        context.activeState back to 'active' at the end of the call, even when zero rows
        were within the undo window and reopened == 0. Calling /undo on a long-closed
        context reactivates it with no cascade members reopened. Documented here rather
        than fixed (app/ code is out of scope for this test task)."""
        from app.models import ClosureChannel, ClosureReason, CommitmentStatus, ContextActiveState, OutputClass
        from tests.factories import auth_headers, make_commitment, make_context

        ctx = make_context(
            db_session, test_user, name="Old Deal", activeState=ContextActiveState.closed.value,
        )
        dep = make_commitment(
            db_session, test_user, context=ctx, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, completedAt=_now() - timedelta(hours=25),
            closureChannel=ClosureChannel.user_action.value,
            closureReason=ClosureReason.context_completed.value,
            closureArtifactId=f"context_cascade:{uuid4()}",
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-closure/context/{ctx.id}/undo", headers=auth_headers(test_user), json={},
        )
        assert response.status_code == 200
        assert response.json()["reopened"] == 0

        db_session.refresh(ctx)
        db_session.refresh(dep)
        assert dep.status == CommitmentStatus.completed  # cascade member untouched
        assert ctx.activeState == ContextActiveState.active.value  # but context flipped anyway

    def test_undo_not_found_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/counterparty-closure/context/{uuid4()}/undo", headers=auth_headers(test_user), json={},
        )
        assert response.status_code == 404
