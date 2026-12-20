"""Tests for the feedback capture system."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.feedback_helpers import (
    DISMISS_REASON_TO_STAGE,
    compute_suggestion_diff,
    derive_failure_stage,
    snapshot_suggestion,
)
from app.models import FailureStage

# ============================================================================
# Unit tests: derive_failure_stage
# ============================================================================

class TestDeriveFailureStage:

    def test_none_reason_returns_none(self):
        assert derive_failure_stage(None) is None

    def test_known_category_maps_to_stage(self):
        assert derive_failure_stage("not_a_commitment") == FailureStage.detection
        assert derive_failure_stage("already_done") == FailureStage.dedup
        assert derive_failure_stage("low_priority") == FailureStage.scoring
        assert derive_failure_stage("duplicate") == FailureStage.dedup
        assert derive_failure_stage("other") == FailureStage.unknown

    def test_unknown_category_maps_to_unknown(self):
        assert derive_failure_stage("something_made_up") == FailureStage.unknown

    def test_completion_and_undo_categories_map_to_detection(self):
        # Completion "No" (Ch2/Ch3 reject) + Undo reasons: the completion
        # classifier / auto-close misfired → detection stage.
        for cat in ("not_done_yet", "partly_done", "wrong_commitment", "wrong_email",
                    "not_actually_done", "premature"):
            assert derive_failure_stage(cat) == FailureStage.detection, cat

    def test_every_mapping_covers_every_category(self):
        expected_categories = {
            # commitment dismiss
            "not_a_commitment", "spam", "already_done", "not_mine", "too_vague",
            "low_priority", "wrong_due_date", "duplicate", "other",
            # WOO (counterparty) dismiss
            "not_a_woo", "wrong_person", "already_received", "im_the_one_who_owes",
            "wrong_date", "no_longer_relevant",
            # closure-suggestion dismiss
            "closure_wrong_match", "closure_still_open",
            # completion "No" reject
            "not_done_yet", "partly_done", "wrong_commitment", "wrong_email",
            # completion undo
            "not_actually_done", "premature",
            # "Already done — Togi missed this" (false_negative on /complete)
            "missed_completion",
            # dev-triage: "just clearing it" — no pipeline failure
            "no_dev_attention",
        }
        assert set(DISMISS_REASON_TO_STAGE.keys()) == expected_categories


# ============================================================================
# Unit tests: compute_suggestion_diff
# ============================================================================

def _make_suggestion(**overrides):
    """Lightweight stand-in for an AISuggestion ORM row (attribute access only)."""
    defaults = {
        "title": "Original title",
        "description": "Original description",
        "suggestedPriority": 50,
        "suggestedDueDate": None,
        "estimatedMinutes": 30,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class TestComputeSuggestionDiff:

    def test_empty_overrides_returns_empty(self):
        s = _make_suggestion()
        assert compute_suggestion_diff(s, {}) == {}

    def test_all_none_overrides_returns_empty(self):
        s = _make_suggestion()
        overrides = {"title": None, "description": None, "priority": None}
        assert compute_suggestion_diff(s, overrides) == {}

    def test_title_change_captured(self):
        s = _make_suggestion(title="Old")
        diff = compute_suggestion_diff(s, {"title": "New"})
        assert diff == {"title": {"before": "Old", "after": "New"}}

    def test_whitespace_only_change_ignored(self):
        s = _make_suggestion(title="Hello world")
        diff = compute_suggestion_diff(s, {"title": "  Hello world  "})
        assert diff == {}

    def test_multiple_fields_changed(self):
        s = _make_suggestion(title="Old", suggestedPriority=30)
        diff = compute_suggestion_diff(s, {"title": "New", "priority": 70})
        assert set(diff.keys()) == {"title", "priority"}
        assert diff["priority"] == {"before": 30, "after": 70}

    def test_duedate_iso_serialization(self):
        dt_old = datetime(2026, 1, 1, tzinfo=timezone.utc)
        dt_new = datetime(2026, 2, 1, tzinfo=timezone.utc)
        s = _make_suggestion(suggestedDueDate=dt_old)
        diff = compute_suggestion_diff(s, {"dueDate": dt_new})
        assert "dueDate" in diff
        assert diff["dueDate"]["before"] == dt_old.isoformat()
        assert diff["dueDate"]["after"] == dt_new.isoformat()

    def test_unchanged_value_skipped(self):
        s = _make_suggestion(suggestedPriority=50)
        diff = compute_suggestion_diff(s, {"priority": 50, "title": "changed"})
        assert "priority" not in diff
        assert "title" in diff

    def test_ignores_unknown_override_fields(self):
        s = _make_suggestion()
        diff = compute_suggestion_diff(s, {"unknown_field_xyz": "hello", "title": "New"})
        assert set(diff.keys()) == {"title"}


# ============================================================================
# Unit tests: snapshot_suggestion
# ============================================================================

class TestSnapshotSuggestion:

    def test_returns_empty_for_non_orm_object(self):
        assert snapshot_suggestion(object()) == {}

    def test_serializes_orm_like_object(self):
        # Mimic the __table__.columns interface.
        col_title = SimpleNamespace(name="title")
        col_priority = SimpleNamespace(name="suggestedPriority")
        col_created = SimpleNamespace(name="createdAt")
        col_id = SimpleNamespace(name="id")
        table = SimpleNamespace(columns=[col_id, col_title, col_priority, col_created])

        the_id = uuid4()
        dt = datetime(2026, 3, 1, tzinfo=timezone.utc)
        suggestion = SimpleNamespace(
            __table__=table,
            id=the_id,
            title="Send proposal",
            suggestedPriority=80,
            createdAt=dt,
        )

        out = snapshot_suggestion(suggestion)
        assert out["title"] == "Send proposal"
        assert out["suggestedPriority"] == 80
        assert out["id"] == str(the_id)
        assert out["createdAt"] == dt.isoformat()


# ============================================================================
# Route-level tests (require DB fixtures; skipped when fixtures unavailable)
# ============================================================================

# These tests exercise the route handlers end-to-end. They depend on
# `client`, `db_session`, and `test_user` fixtures, which are expected to be
# provided by a conftest.py that wires up a test database. When those
# fixtures are absent in a given environment (e.g. unit-test-only runs),
# these classes are skipped cleanly instead of failing setup.

def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


_ROUTE_TESTS_SKIP = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


@_ROUTE_TESTS_SKIP
class TestDismissFeedbackRoute:
    """Legacy /api/suggestions/{id}/dismiss is permanently 410 Gone after the
    commitment-architecture cutover. Current dismiss-feedback semantics are
    covered against /api/commitments in test_commitments_api.py."""

    def test_legacy_dismiss_returns_410_and_writes_no_feedback(
        self, client, db_session, test_user
    ):
        from app.models import SuggestionFeedback
        from tests.factories import token_for

        token = token_for(test_user)
        response = client.post(
            f"/api/suggestions/{uuid4()}/dismiss",
            headers={"Authorization": f"Bearer {token}"},
            json={"reasonCategory": "not_a_commitment", "reasonText": "Just a newsletter"},
        )
        assert response.status_code == 410
        assert db_session.query(SuggestionFeedback).count() == 0


@_ROUTE_TESTS_SKIP
class TestAcceptEditDiffRoute:
    """Legacy /api/suggestions/{id}/accept is permanently 410 Gone after the
    commitment-architecture cutover. Current edit-diff feedback semantics are
    covered against /api/commitments in test_commitments_api.py."""

    def test_legacy_accept_returns_410_and_writes_no_feedback(
        self, client, db_session, test_user
    ):
        from app.models import SuggestionFeedback
        from tests.factories import token_for

        token = token_for(test_user)
        response = client.post(
            f"/api/suggestions/{uuid4()}/accept",
            headers={"Authorization": f"Bearer {token}"},
            json={"title": "User edited title", "priority": 70},
        )
        assert response.status_code == 410
        assert db_session.query(SuggestionFeedback).count() == 0


@_ROUTE_TESTS_SKIP
class TestFalseNegativeRoute:
    """POST /api/feedback/false-negative + GET /api/feedback/candidates/emails."""

    def test_requires_exactly_one_ref(
        self, client, test_user
    ):
        from tests.factories import token_for

        token = token_for(test_user)
        response = client.post(
            "/api/feedback/false-negative",
            headers={"Authorization": f"Bearer {token}"},
            json={"reasonCategory": "missed_deadline", "reasonText": "x"},
        )
        assert response.status_code == 400

    def test_by_gmail_message_id_resolves_to_email_processed(
        self, client, db_session, test_user
    ):
        from app.models import EmailProcessed, SuggestionFeedback
        from tests.factories import token_for

        email = EmailProcessed(
            id=uuid4(),
            userId=test_user.id,
            emailId="gmail-msg-xyz",
            subject="Missed one",
            from_="sender@example.com",
            actionItemsExtracted=0,
        )
        db_session.add(email)
        db_session.commit()

        token = token_for(test_user)
        response = client.post(
            "/api/feedback/false-negative",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "gmailMessageId": "gmail-msg-xyz",
                "reasonCategory": "missed_deadline",
                "reasonText": "Friday deadline was clear",
            },
        )
        assert response.status_code == 200

        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.emailProcessedId == email.id
        ).one()
        assert row.feedbackType.value == "false_negative"
        assert row.reasonCategory == "missed_deadline"

    def test_unknown_gmail_message_id_returns_404(
        self, client, test_user
    ):
        from tests.factories import token_for

        token = token_for(test_user)
        response = client.post(
            "/api/feedback/false-negative",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "gmailMessageId": "does-not-exist",
                "reasonCategory": "other",
                "reasonText": "x",
            },
        )
        assert response.status_code == 404

    def test_cross_user_isolation(
        self, client, db_session, test_user
    ):
        """User A cannot submit a false-neg for User B's emailProcessedId."""
        from app.models import EmailProcessed, User
        from tests.factories import token_for

        other_user = User(id=uuid4(), email="other@example.com")
        db_session.add(other_user)
        db_session.commit()

        other_email = EmailProcessed(
            id=uuid4(),
            userId=other_user.id,
            emailId="other-msg",
            subject="Other's email",
            from_="someone@else.com",
        )
        db_session.add(other_email)
        db_session.commit()

        token = token_for(test_user)
        response = client.post(
            "/api/feedback/false-negative",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "emailProcessedId": str(other_email.id),
                "reasonCategory": "other",
                "reasonText": "x",
            },
        )
        assert response.status_code == 404

    def test_candidates_endpoint_scopes_to_user_and_zero_detections(
        self, client, db_session, test_user
    ):
        from app.models import EmailProcessed
        from tests.factories import token_for

        mine_zero = EmailProcessed(
            id=uuid4(),
            userId=test_user.id,
            emailId="mine-0",
            subject="Mine, zero detects",
            from_="a@example.com",
            actionItemsExtracted=0,
        )
        mine_detected = EmailProcessed(
            id=uuid4(),
            userId=test_user.id,
            emailId="mine-d",
            subject="Mine, detected",
            from_="a@example.com",
            actionItemsExtracted=2,
        )
        db_session.add_all([mine_zero, mine_detected])
        db_session.commit()

        token = token_for(test_user)
        response = client.get(
            "/api/feedback/candidates/emails",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        data = response.json()
        ids = {row["emailId"] for row in data}
        assert "mine-0" in ids
        assert "mine-d" not in ids


@_ROUTE_TESTS_SKIP
class TestCompletionFeedbackRoute:
    """Completion "No" (completion-prompt/dismiss) + Undo (reopen) feedback writes.

    Both endpoints keep their suppression/reopen behaviour regardless; a
    SuggestionFeedback(pipeline='completion_v1') row is written ONLY when the
    caller supplies a reason (reasonCategory/reasonText)."""

    def _completed_commitment(self, db_session, test_user):
        from datetime import datetime, timezone

        from app.models import Commitment, CommitmentStatus
        c = Commitment(
            id=uuid4(),
            userId=test_user.id,
            title="Send the signed quote",
            description="Send it",
            status=CommitmentStatus.completed,
            completedAt=datetime.now(timezone.utc),
            closureChannel="outbound_match",
            closureArtifactId="msg-close-1",
        )
        db_session.add(c)
        db_session.commit()
        return c

    def test_completion_no_with_reason_writes_reject_row(self, client, db_session, test_user):
        from app.models import Commitment, CommitmentStatus, SuggestionFeedback
        from tests.factories import token_for
        c = Commitment(
            id=uuid4(), userId=test_user.id, title="Reply to Maya",
            description="x", status=CommitmentStatus.detected,
        )
        db_session.add(c)
        db_session.commit()

        token = token_for(test_user)
        response = client.post(
            f"/api/commitments/{c.id}/completion-prompt/dismiss",
            headers={"Authorization": f"Bearer {token}"},
            json={"artifactId": "msg-1", "channel": "outbound_match",
                  "reasonCategory": "not_done_yet", "reasonText": "still drafting"},
        )
        assert response.status_code == 200
        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == c.id,
            SuggestionFeedback.pipeline == "completion_v1",
        ).one()
        assert row.feedbackType.value == "reject"
        assert row.reasonCategory == "not_done_yet"
        assert row.reasonText == "still drafting"
        assert row.failureStage == FailureStage.detection

    def test_completion_no_without_reason_writes_no_feedback(self, client, db_session, test_user):
        from app.models import Commitment, CommitmentStatus, SuggestionFeedback
        from tests.factories import token_for
        c = Commitment(
            id=uuid4(), userId=test_user.id, title="Reply to Maya",
            description="x", status=CommitmentStatus.detected,
        )
        db_session.add(c)
        db_session.commit()

        token = token_for(test_user)
        response = client.post(
            f"/api/commitments/{c.id}/completion-prompt/dismiss",
            headers={"Authorization": f"Bearer {token}"},
            json={"artifactId": "msg-1", "channel": "outbound_match"},
        )
        assert response.status_code == 200
        rows = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == c.id,
            SuggestionFeedback.pipeline == "completion_v1",
        ).all()
        assert rows == []

    def test_reopen_with_reason_writes_undo_row(self, client, db_session, test_user):
        from app.models import SuggestionFeedback
        from tests.factories import token_for
        c = self._completed_commitment(db_session, test_user)

        token = token_for(test_user)
        response = client.post(
            f"/api/commitments/{c.id}/reopen",
            headers={"Authorization": f"Bearer {token}"},
            json={"reasonCategory": "not_actually_done", "reasonText": "still open"},
        )
        assert response.status_code == 200
        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == c.id,
            SuggestionFeedback.pipeline == "completion_v1",
        ).one()
        assert row.feedbackType.value == "undo"
        assert row.reasonCategory == "not_actually_done"

    def test_reopen_of_auto_close_without_reason_files_undo_ticket(self, client, db_session, test_user):
        """Undo of a Ch2/Ch3 auto-close ALWAYS files an undo dev ticket — the classifier
        closed something the user says isn't done — even with no reason given. (A manual
        Done→Undo with no reason files nothing; covered in test_commitments_api.)"""
        from app.models import FeedbackType, SuggestionFeedback
        from tests.factories import token_for
        c = self._completed_commitment(db_session, test_user)  # closureChannel=outbound_match

        token = token_for(test_user)
        response = client.post(
            f"/api/commitments/{c.id}/reopen",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        (row,) = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == c.id,
            SuggestionFeedback.pipeline == "completion_v1",
        ).all()
        assert row.feedbackType == FeedbackType.undo
        assert row.reasonCategory is None
        assert row.devStatus == "new"


@_ROUTE_TESTS_SKIP

class TestDevStatusTriage:
    """Feedback tracker statuses: PATCH /api/feedback/{id}/status and /{id}, the
    2-working-day New limit, dashboard filters, and capture-time auto-archive."""

    def _feedback_row(self, db_session, test_user, **overrides):
        from app.models import FeedbackType, SuggestionFeedback
        row = SuggestionFeedback(
            id=uuid4(),
            userId=test_user.id,
            feedbackType=overrides.pop("feedbackType", FeedbackType.dismiss),
            # None = never grouped, so each helper row stays its own ticket
            reasonCategory=overrides.pop("reasonCategory", None),
            pipeline="commitment_v1",
            **overrides,
        )
        db_session.add(row)
        db_session.commit()
        return row

    def _h(self, user):
        from tests.factories import token_for
        return {"Authorization": f"Bearer {token_for(user)}"}

    def test_new_row_defaults(self, db_session, test_user):
        row = self._feedback_row(db_session, test_user)
        db_session.refresh(row)
        assert row.devStatus == "new"
        assert row.priority == "med"

    def test_done_requires_note_and_stamps_completion(self, client, db_session, test_user):
        row = self._feedback_row(db_session, test_user)
        h = self._h(test_user)
        r = client.patch(f"/api/feedback/{row.id}/status", headers=h, json={"devStatus": "done"})
        assert r.status_code == 422
        r = client.patch(f"/api/feedback/{row.id}/status", headers=h,
                         json={"devStatus": "done", "resolutionNote": "  Fixed in PR #80  "})
        assert r.status_code == 200
        db_session.refresh(row)
        assert row.devStatus == "done"
        assert row.resolutionNote == "Fixed in PR #80"
        assert row.completedAt is not None
        assert row.devStatusBy == test_user.email

    def test_archived_requires_note(self, client, db_session, test_user):
        row = self._feedback_row(db_session, test_user)
        h = self._h(test_user)
        assert client.patch(f"/api/feedback/{row.id}/status", headers=h,
                            json={"devStatus": "archived", "resolutionNote": "  "}).status_code == 422
        assert client.patch(f"/api/feedback/{row.id}/status", headers=h,
                            json={"devStatus": "archived", "resolutionNote": "Duplicate of FB-118"}).status_code == 200

    def test_invalid_status_and_unknown_id(self, client, test_user):
        h = self._h(test_user)
        assert client.patch(f"/api/feedback/{uuid4()}/status", headers=h,
                            json={"devStatus": "completed"}).status_code == 422
        assert client.patch(f"/api/feedback/{uuid4()}/status", headers=h,
                            json={"devStatus": "discuss"}).status_code == 404

    def test_in_progress_stamps_start_date_once(self, client, db_session, test_user):
        row = self._feedback_row(db_session, test_user, devStartDate=date(2026, 1, 5))
        h = self._h(test_user)
        client.patch(f"/api/feedback/{row.id}/status", headers=h, json={"devStatus": "in_progress"})
        db_session.refresh(row)
        assert row.devStartDate == date(2026, 1, 5)  # kept
        fresh = self._feedback_row(db_session, test_user)
        client.patch(f"/api/feedback/{fresh.id}/status", headers=h, json={"devStatus": "in_progress"})
        db_session.refresh(fresh)
        assert fresh.devStartDate == datetime.now(timezone.utc).date()

    def test_back_to_new_clears_everything(self, client, db_session, test_user):
        row = self._feedback_row(
            db_session, test_user, devStatus="done", devStatusAt=datetime.now(timezone.utc),
            devStatusBy="x@example.com", devStartDate=date(2026, 1, 5), devTargetDate=date(2026, 1, 9),
            completedAt=datetime.now(timezone.utc), resolutionNote="done",
            verifyStep="internal", reviewOn=date(2026, 2, 1), reviewTrigger="after launch",
        )
        r = client.patch(f"/api/feedback/{row.id}/status", headers=self._h(test_user), json={"devStatus": "new"})
        assert r.status_code == 200
        db_session.refresh(row)
        assert (row.devStatusAt, row.devStatusBy, row.devStartDate, row.devTargetDate,
                row.completedAt, row.resolutionNote) == (None,) * 6
        assert (row.verifyStep, row.reviewOn, row.reviewTrigger, row.reviewAfterId) == (None,) * 4

    def test_resaving_note_keeps_close_date(self, client, db_session, test_user):
        closed = datetime(2026, 1, 5, tzinfo=timezone.utc)
        row = self._feedback_row(db_session, test_user, devStatus="done", completedAt=closed, resolutionNote="v1")
        r = client.patch(f"/api/feedback/{row.id}/status", headers=self._h(test_user),
                         json={"devStatus": "done", "resolutionNote": "v2"})
        assert r.status_code == 200
        db_session.refresh(row)
        assert row.resolutionNote == "v2" and row.completedAt == closed

    def test_reopen_closed_ticket_clears_completion(self, client, db_session, test_user):
        row = self._feedback_row(db_session, test_user, devStatus="archived",
                                 completedAt=datetime.now(timezone.utc), resolutionNote="dup")
        client.patch(f"/api/feedback/{row.id}/status", headers=self._h(test_user), json={"devStatus": "discuss"})
        db_session.refresh(row)
        assert row.devStatus == "discuss"
        assert row.completedAt is None

    def test_verifying_defaults_step(self, client, db_session, test_user):
        row = self._feedback_row(db_session, test_user)
        h = self._h(test_user)
        client.patch(f"/api/feedback/{row.id}/status", headers=h, json={"devStatus": "verifying"})
        db_session.refresh(row)
        assert row.verifyStep == "internal"
        assert client.patch(f"/api/feedback/{row.id}/status", headers=h,
                            json={"devStatus": "verifying", "verifyStep": "moon"}).status_code == 422
        client.patch(f"/api/feedback/{row.id}/status", headers=h,
                     json={"devStatus": "verifying", "verifyStep": "founders"})
        db_session.refresh(row)
        assert row.verifyStep == "founders"

    def test_target_date_written_only_when_sent(self, client, db_session, test_user):
        row = self._feedback_row(db_session, test_user, devStatus="in_progress", devTargetDate=date(2026, 11, 1))
        h = self._h(test_user)
        client.patch(f"/api/feedback/{row.id}/status", headers=h, json={"devStatus": "verifying"})
        db_session.refresh(row)
        assert row.devTargetDate == date(2026, 11, 1)
        client.patch(f"/api/feedback/{row.id}/status", headers=h, json={"devStatus": "verifying", "devTargetDate": None})
        db_session.refresh(row)
        assert row.devTargetDate is None

    def test_patch_ticket_fields(self, client, db_session, test_user):
        from tests.factories import make_user
        row = self._feedback_row(db_session, test_user)
        h = self._h(test_user)
        r = client.patch(f"/api/feedback/{row.id}", headers=h,
                         json={"title": " Wrong owner ", "priority": "high", "assigneeId": str(test_user.id),
                               "devTargetDate": "2026-11-02"})
        assert r.status_code == 200
        db_session.refresh(row)
        assert (row.title, row.priority, row.assigneeId, row.devTargetDate) == (
            "Wrong owner", "high", test_user.id, date(2026, 11, 2))
        assert client.patch(f"/api/feedback/{row.id}", headers=h, json={"priority": "urgent"}).status_code == 422
        outsider = make_user(db_session, email=f"o-{uuid4().hex[:6]}@customer.com")
        db_session.commit()
        assert client.patch(f"/api/feedback/{row.id}", headers=h,
                            json={"assigneeId": str(outsider.id)}).status_code == 422
        assert client.patch(f"/api/feedback/{row.id}", headers=h, json={"ticketType": "ui"}).status_code == 422
        client.patch(f"/api/feedback/{row.id}", headers=h, json={"assigneeId": None})
        db_session.refresh(row)
        assert row.assigneeId is None

    def test_manual_ticket_type_switch(self, client, db_session, test_user):
        from app.models import FeedbackType
        row = self._feedback_row(db_session, test_user, feedbackType=FeedbackType.manual_ui, title="Flicker")
        client.patch(f"/api/feedback/{row.id}", headers=self._h(test_user), json={"ticketType": "backend"})
        db_session.refresh(row)
        assert row.feedbackType == FeedbackType.manual_backend

    def test_dashboard_row_fields_and_filters(self, client, db_session, test_user):
        from app.models import FeedbackType
        a = self._feedback_row(db_session, test_user, priority="high", assigneeId=test_user.id,
                               reasonCategory="not_mine")
        b = self._feedback_row(db_session, test_user, feedbackType=FeedbackType.false_negative, reasonCategory=None)
        self._feedback_row(db_session, test_user, devStatus="done", completedAt=datetime.now(timezone.utc),
                           resolutionNote="x")
        h = self._h(test_user)
        rows = client.get("/api/feedback/dashboard", headers=h, params={"devStatus": "new"}).json()["rows"]
        assert {r["id"] for r in rows} == {str(a.id), str(b.id)}
        by_id = {r["id"]: r for r in rows}
        assert by_id[str(a.id)]["ticketType"] == "dismissed"
        assert by_id[str(a.id)]["title"] == "Dismissed: not mine"
        assert by_id[str(a.id)]["assigneeName"] == test_user.name
        assert by_id[str(b.id)]["ticketType"] == "missed"
        assert [r["id"] for r in client.get("/api/feedback/dashboard", headers=h,
                                             params={"ticketType": "missed"}).json()["rows"]] == [str(b.id)]
        assert [r["id"] for r in client.get("/api/feedback/dashboard", headers=h,
                                             params={"priority": "high"}).json()["rows"]] == [str(a.id)]
        unassigned = client.get("/api/feedback/dashboard", headers=h, params={"assigneeId": "none"}).json()["rows"]
        assert str(a.id) not in {r["id"] for r in unassigned}

    def test_new_limit_dates(self, monkeypatch):
        from app.config import settings
        from app.feedback_helpers import new_limit_date
        monkeypatch.setattr(settings, "FEEDBACK_NEW_LIMIT_WORKDAYS", 2)
        utc = timezone.utc
        assert new_limit_date(datetime(2026, 10, 19, 9, tzinfo=utc)) == date(2026, 10, 21)  # Mon -> Wed
        assert new_limit_date(datetime(2026, 10, 23, 9, tzinfo=utc)) == date(2026, 10, 27)  # Fri -> Tue
        assert new_limit_date(datetime(2026, 10, 24, 9, tzinfo=utc)) == date(2026, 10, 27)  # Sat -> Tue
        assert new_limit_date(datetime(2026, 10, 25, 9, tzinfo=utc)) == date(2026, 10, 27)  # Sun -> Tue

    def test_feedback_sla_pure(self):
        from app.feedback_helpers import feedback_sla
        utc = timezone.utc
        now = datetime(2026, 10, 21, 12, tzinfo=utc)  # Wednesday
        today = now.date()
        mon = SimpleNamespace(devStatus="new", createdAt=datetime(2026, 10, 19, 9, tzinfo=utc))   # limit Wed
        fri = SimpleNamespace(devStatus="new", createdAt=datetime(2026, 10, 16, 9, tzinfo=utc))   # limit Tue
        tue = SimpleNamespace(devStatus="new", createdAt=datetime(2026, 10, 20, 9, tzinfo=utc))   # limit Thu
        assert feedback_sla(mon, now)[1] == "due_soon"
        assert feedback_sla(fri, now)[1] == "overdue"
        assert feedback_sla(tue, now)[1] == "ok"
        assert feedback_sla(tue, now)[0] == datetime(2026, 10, 23, tzinfo=utc)
        no_target = SimpleNamespace(devStatus="in_progress", createdAt=fri.createdAt, devTargetDate=None)
        assert feedback_sla(no_target, now) == (None, None)
        missed = SimpleNamespace(devStatus="discuss", createdAt=now, devTargetDate=today - timedelta(days=1))
        due_today = SimpleNamespace(devStatus="verifying", createdAt=now, devTargetDate=today)
        assert feedback_sla(missed, now)[1] == "overdue"
        assert feedback_sla(due_today, now)[1] == "due_soon"
        for closed in ("long_term", "done", "archived"):
            assert feedback_sla(SimpleNamespace(devStatus=closed, createdAt=fri.createdAt,
                                                devTargetDate=today - timedelta(days=3)), now) == (None, None)
        naive = SimpleNamespace(devStatus="new", createdAt=datetime(2026, 10, 20, 9))
        assert feedback_sla(naive, now)[1] == "ok"

    def test_feedback_sla_start_exempts_backlog(self, monkeypatch):
        from app.config import settings
        from app.feedback_helpers import feedback_sla
        now = datetime.now(timezone.utc)
        monkeypatch.setattr(settings, "FEEDBACK_SLA_START_AT", now - timedelta(hours=10))
        old = SimpleNamespace(devStatus="new", createdAt=now - timedelta(days=20))
        assert feedback_sla(old, now) == (None, None)

    def test_dashboard_sla_filter_and_stats(self, client, db_session, test_user):
        from app.feedback_helpers import new_limit_date
        now = datetime.now(timezone.utc)
        today = now.date()
        self._feedback_row(db_session, test_user)  # fresh -> ok
        stale = self._feedback_row(db_session, test_user, createdAt=now - timedelta(days=10))
        due_day = now - timedelta(days=1)
        while new_limit_date(due_day) != today:  # find a creation day whose limit is today
            due_day -= timedelta(days=1)
            if (now - due_day).days > 7:
                due_day = None
                break
        due_new = self._feedback_row(db_session, test_user, createdAt=due_day) if due_day else None
        self._feedback_row(db_session, test_user, devStatus="done", completedAt=now, resolutionNote="x",
                           createdAt=now - timedelta(days=10))
        self._feedback_row(db_session, test_user, devStatus="long_term", createdAt=now - timedelta(days=10),
                           devTargetDate=today - timedelta(days=2))
        missed = self._feedback_row(db_session, test_user, devStatus="in_progress",
                                    devTargetDate=today - timedelta(days=1))
        due_today = self._feedback_row(db_session, test_user, devStatus="verifying", devTargetDate=today)
        self._feedback_row(db_session, test_user, devStatus="in_progress", createdAt=now - timedelta(days=10))
        h = self._h(test_user)

        overdue = client.get("/api/feedback/dashboard", headers=h, params={"sla": "overdue"}).json()
        assert {r["id"] for r in overdue["rows"]} == {str(stale.id), str(missed.id)}
        assert all(r["slaState"] == "overdue" for r in overdue["rows"])

        expected_soon = {str(due_today.id)} | ({str(due_new.id)} if due_new else set())
        due_soon = client.get("/api/feedback/dashboard", headers=h, params={"sla": "due_soon"}).json()
        assert {r["id"] for r in due_soon["rows"]} == expected_soon

        stats = client.get("/api/feedback/dashboard/stats", headers=h,
                           params={"since": (now - timedelta(hours=24)).isoformat()}).json()
        assert stats["slaOverdue"] == 2
        # fresh, stale, missed, due_today, undated in_progress (+ due_new); not long_term / done
        assert stats["openTickets"] == 5 + (1 if due_new else 0)
        assert stats["unassignedOpen"] == stats["openTickets"]
        assert stats["newOverLimit"] == 1
        assert stats["slaDueSoon"] == len(expected_soon)

    def test_skip_like_closure_reasons_land_archived(self, db_session, test_user):
        from app.models import FeedbackType, SuggestionFeedback

        def _row(reason):
            r = SuggestionFeedback(userId=test_user.id, feedbackType=FeedbackType.dismiss,
                                   reasonCategory=reason, pipeline="closure_v1")
            db_session.add(r)
            db_session.commit()
            db_session.refresh(r)
            return r

        row = _row("closure_suggestion_dismissed")
        assert row.devStatus == "archived"
        assert row.devStatusBy == "auto"
        assert row.resolutionNote == "Known no-fix case. Archived automatically."
        assert row.completedAt is not None
        assert _row("closure_wrong_match").devStatus == "new"

    def test_confirm_rows_land_archived(self, db_session, test_user):
        from app.models import FeedbackType, SuggestionFeedback

        def _row(kind, reason):
            r = SuggestionFeedback(userId=test_user.id, feedbackType=kind,
                                   reasonCategory=reason, pipeline="closure_v1")
            db_session.add(r)
            db_session.commit()
            db_session.refresh(r)
            return r

        assert _row(FeedbackType.confirm, "auto_closed").devStatus == "archived"
        assert _row(FeedbackType.reopen, "context_cascade_undo").devStatus == "new"

    @pytest.mark.parametrize("reason,expected", [("no_dev_attention", "archived"), ("not_mine", "new")])
    def test_dismiss_route_triage(self, client, db_session, test_user, reason, expected):
        from app.models import Commitment, CommitmentStatus, SuggestionFeedback
        c = Commitment(id=uuid4(), userId=test_user.id, title="X", description="x",
                       status=CommitmentStatus.detected)
        db_session.add(c)
        db_session.commit()
        r = client.post(f"/api/commitments/{c.id}/dismiss", headers=self._h(test_user),
                        json={"reasonCategory": reason})
        assert r.status_code == 200
        row = db_session.query(SuggestionFeedback).filter(SuggestionFeedback.commitmentId == c.id).one()
        assert row.devStatus == expected


class TestDiscussAndLongTerm:
    """Second review round: Discuss can't sit quietly; Long Term needs a review date."""

    def _row(self, db_session, test_user, **kw):
        from app.models import FeedbackType, SuggestionFeedback
        r = SuggestionFeedback(id=uuid4(), userId=test_user.id, feedbackType=FeedbackType.dismiss,
                               pipeline="commitment_v1", **kw)
        db_session.add(r)
        db_session.commit()
        return r

    def _h(self, user):
        from tests.factories import token_for
        return {"Authorization": f"Bearer {token_for(user)}"}

    def test_discuss_limit_pure(self, monkeypatch):
        from app.config import settings
        from app.feedback_helpers import discuss_limit_date, feedback_sla
        monkeypatch.setattr(settings, "FEEDBACK_DISCUSS_LIMIT_WORKDAYS", 3)
        utc = timezone.utc
        assert discuss_limit_date(datetime(2026, 10, 19, 9, tzinfo=utc)) == date(2026, 10, 22)  # Mon -> Thu
        now = datetime(2026, 10, 22, 12, tzinfo=utc)
        mon = SimpleNamespace(devStatus="discuss", createdAt=now, devTargetDate=None,
                              devStatusAt=datetime(2026, 10, 19, 9, tzinfo=utc))
        fri = SimpleNamespace(devStatus="discuss", createdAt=now, devTargetDate=None,
                              devStatusAt=datetime(2026, 10, 16, 9, tzinfo=utc))
        dated = SimpleNamespace(devStatus="discuss", createdAt=now, devTargetDate=date(2026, 11, 30),
                                devStatusAt=fri.devStatusAt)
        assert feedback_sla(mon, now)[1] == "due_soon"
        assert feedback_sla(fri, now)[1] == "overdue"
        assert feedback_sla(dated, now)[1] == "ok"  # a target date wins

    def test_discuss_overdue_in_sql(self, client, db_session, test_user):
        now = datetime.now(timezone.utc)
        old = self._row(db_session, test_user, devStatus="discuss", devStatusAt=now - timedelta(days=10))
        self._row(db_session, test_user, devStatus="discuss", devStatusAt=now)
        rows = client.get("/api/feedback/dashboard", headers=self._h(test_user), params={"sla": "overdue"}).json()["rows"]
        assert [r["id"] for r in rows] == [str(old.id)]

    def test_status_stamp_only_on_entry(self, client, db_session, test_user):
        entered = datetime.now(timezone.utc) - timedelta(days=5)
        row = self._row(db_session, test_user, devStatus="discuss", devStatusAt=entered)
        client.patch(f"/api/feedback/{row.id}/status", headers=self._h(test_user),
                     json={"devStatus": "discuss", "devTargetDate": "2026-12-01"})
        db_session.refresh(row)
        assert abs((row.devStatusAt - entered).total_seconds()) < 1

    def test_long_term_defaults_review_date(self, client, db_session, test_user):
        from app.config import settings
        row = self._row(db_session, test_user)
        r = client.patch(f"/api/feedback/{row.id}/status", headers=self._h(test_user),
                         json={"devStatus": "long_term", "reviewTrigger": " after UI detail bar ships "})
        assert r.status_code == 200
        db_session.refresh(row)
        today = datetime.now(timezone.utc).date()
        assert row.reviewOn == today + timedelta(days=settings.FEEDBACK_LONG_TERM_REVIEW_DAYS)
        assert row.reviewTrigger == "after UI detail bar ships"

    def test_long_term_due_by_date_or_blocker(self, client, db_session, test_user):
        today = datetime.now(timezone.utc).date()
        blocker = self._row(db_session, test_user, devStatus="in_progress")
        by_date = self._row(db_session, test_user, devStatus="long_term", reviewOn=today - timedelta(days=1))
        by_blocker = self._row(db_session, test_user, devStatus="long_term",
                               reviewOn=today + timedelta(days=20), reviewAfterId=blocker.id)
        self._row(db_session, test_user, devStatus="long_term", reviewOn=today + timedelta(days=20))
        h = self._h(test_user)
        due = lambda: {r["id"] for r in client.get(  # noqa: E731
            "/api/feedback/dashboard", headers=h, params={"review": "due"}).json()["rows"]}
        assert due() == {str(by_date.id)}
        client.patch(f"/api/feedback/{blocker.id}/status", headers=h,
                     json={"devStatus": "done", "resolutionNote": "shipped"})
        assert due() == {str(by_date.id), str(by_blocker.id)}
        assert client.get("/api/feedback/dashboard/stats", headers=h).json()["dueForReview"] == 2
        rows = client.get("/api/feedback/dashboard", headers=h, params={"devStatus": "long_term"}).json()["rows"]
        assert {r["id"]: r["dueForReview"] for r in rows}[str(by_blocker.id)] is True

    def test_review_after_validation(self, client, db_session, test_user):
        row = self._row(db_session, test_user)
        h = self._h(test_user)
        assert client.patch(f"/api/feedback/{row.id}/status", headers=h,
                            json={"devStatus": "long_term", "reviewAfterId": str(row.id)}).status_code == 422
        assert client.patch(f"/api/feedback/{row.id}/status", headers=h,
                            json={"devStatus": "long_term", "reviewAfterId": str(uuid4())}).status_code == 422
