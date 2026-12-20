"""API/state-machine tests for /api/commitments — the accept/dismiss/edit/
complete/reopen lifecycle, manual adds (from-email, waiting-on), and the
merge/split composition round-trip.

These pin the commitment cardinal state machine at the HTTP boundary:
detected → (accept) pending → (complete) completed → (reopen ≤24h) pending,
with feedback rows (commitment_v1/counterparty_v1/completion_v1) as side effects.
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


class TestAccept:
    def test_plain_accept_creates_linked_task(self, client, db_session, test_user):
        from app.models import CommitmentStatus, Task
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user, title="Send order form")
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/accept",
            headers=auth_headers(test_user), json={},
        )
        assert response.status_code == 200

        db_session.refresh(commitment)
        assert commitment.status == CommitmentStatus.pending
        assert commitment.acceptedAt is not None

        task = db_session.query(Task).filter(Task.commitmentId == commitment.id).one()
        assert task.title == "Send order form"
        assert task.agendaOrder is None  # plain accept → "to order" queue

    def test_double_accept_rejected(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user)
        db_session.commit()
        headers = auth_headers(test_user)

        assert client.post(f"/api/commitments/{commitment.id}/accept", headers=headers, json={}).status_code == 200
        assert client.post(f"/api/commitments/{commitment.id}/accept", headers=headers, json={}).status_code == 400

    def test_accept_unknown_id_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(f"/api/commitments/{uuid4()}/accept", headers=auth_headers(test_user), json={})
        assert response.status_code == 404

    def test_accept_with_overrides_writes_edit_feedback(self, client, db_session, test_user):
        from app.models import FeedbackType, SuggestionFeedback
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user, title="AI title")
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/accept",
            headers=auth_headers(test_user),
            json={"title": "User edited title", "priority": 70},
        )
        assert response.status_code == 200

        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == commitment.id,
            SuggestionFeedback.feedbackType == FeedbackType.edit,
        ).one()
        assert row.pipeline == "commitment_v1"
        assert "title" in row.editDiff
        assert row.editDiff["title"]["after"] == "User edited title"

    def test_accept_copies_detection_flags_and_readers_survive(self, client, db_session, test_user):
        """Commitment.flags is a LIST (detection flags); Task.flags readers treat
        it as a dict behind isinstance guards. Accepting a flagged commitment
        must not 500 any downstream task reader (the known list-vs-dict trap)."""
        from app.models import Task
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(
            db_session, test_user, flags=["ownership_ambiguity", "low_specificity"]
        )
        db_session.commit()
        headers = auth_headers(test_user)

        response = client.post(f"/api/commitments/{commitment.id}/accept", headers=headers, json={})
        assert response.status_code == 200
        task = db_session.query(Task).filter(Task.commitmentId == commitment.id).one()
        assert task.flags == ["ownership_ambiguity", "low_specificity"]

        # Readers that touch task.flags must tolerate the list shape.
        assert client.get("/api/tasks/", headers=headers).status_code == 200
        assert client.get(f"/api/tasks/{task.id}", headers=headers).status_code == 200


class TestDismiss:
    def test_dismiss_with_reason_writes_feedback_row(self, client, db_session, test_user):
        from app.models import CommitmentStatus, FailureStage, FeedbackType, SuggestionFeedback
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user, title="Send proposal")
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/dismiss",
            headers=auth_headers(test_user),
            json={"reasonCategory": "not_a_commitment", "reasonText": "Just a newsletter"},
        )
        assert response.status_code == 200

        db_session.refresh(commitment)
        assert commitment.status == CommitmentStatus.dismissed
        assert commitment.dismissedAt is not None

        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == commitment.id
        ).one()
        assert row.feedbackType == FeedbackType.dismiss
        assert row.pipeline == "commitment_v1"
        assert row.reasonCategory == "not_a_commitment"
        assert row.failureStage == FailureStage.detection
        assert row.originalSuggestion["title"] == "Send proposal"

    def test_dismiss_without_body_is_a_skip_and_lands_pretriaged(self, client, db_session, test_user):
        """No reason + no text = 'Togi did nothing wrong' from ANY client: the row is kept for
        calibration but recorded as no_dev_attention and pre-triaged — never a dev ticket."""
        from app.models import SuggestionFeedback
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user)
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/dismiss", headers=auth_headers(test_user)
        )
        assert response.status_code == 200
        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == commitment.id
        ).one()
        assert row.reasonCategory == "no_dev_attention"
        assert row.reasonText is None
        assert row.devStatus == "archived"
        assert row.devStatusBy == "auto"

    def _ctx_with_slot(self, db_session, test_user):
        from tests.factories import make_context
        return make_context(db_session, test_user, name="Acme rollout", responsibilityAssessment={
            "decision": "user", "confidence": 0.9, "reasoning": "gate a",
            "evaluatedAt": "2026-09-01T00:00:00+00:00",
            "ownership": {"bob@acme.com": {
                "project_label": "Old project", "project_owner": "Bob", "user_is_owner": True,
                "confidence": 0.8, "reasoning": "x", "evaluatedAt": "2026-09-01T00:00:00+00:00",
            }},
        })

    def _woo(self, db_session, test_user, ctx):
        from app.models import OutputClass
        from tests.factories import make_commitment
        c = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            context=ctx, counterpartyName="Bob", counterpartyEmailOrDomain="bob@acme.com",
            sourceThreadId="thr-1",
            # What the card itself says (the ⓘ) — the "before" of any correction.
            ownership={"project_label": "Old project", "project_owner": "Bob", "user_is_owner": True,
                       "confidence": 0.8, "reasoning": "x", "source": "detection"},
        )
        db_session.commit()
        return c

    def test_woo_dismiss_correction_writes_diff_and_sticky_ownership(self, client, db_session, test_user):
        from app.models import SuggestionFeedback
        from tests.factories import auth_headers

        ctx = self._ctx_with_slot(db_session, test_user)
        commitment = self._woo(db_session, test_user, ctx)
        response = client.post(
            f"/api/commitments/{commitment.id}/dismiss", headers=auth_headers(test_user),
            json={"reasonCategory": "wrong_person", "correctedProject": "New project", "correctedOwner": "Carol"},
        )
        assert response.status_code == 200

        row = db_session.query(SuggestionFeedback).filter(SuggestionFeedback.commitmentId == commitment.id).one()
        assert row.editDiff == {
            "project": {"before": "Old project", "after": "New project"},
            "projectOwner": {"before": "Bob", "after": "Carol"},
        }
        db_session.refresh(ctx)
        slot = ctx.responsibilityAssessment["ownership"]["bob@acme.com"]
        assert slot["project_label"] == "New project"
        assert slot["project_owner"] == "Carol"
        assert slot["user_is_owner"] is False   # Carol ≠ the user → later inbound WOOs on that thread hidden
        assert slot["override"] == "user"
        assert slot["thread_id"] == "thr-1"     # scoped to this thread, not to Bob
        assert ctx.responsibilityAssessment["decision"] == "user"  # Gate A slot untouched
        db_session.refresh(commitment)
        assert commitment.ownership["project_label"] == "New project"
        assert commitment.ownership["override"] == "user"

    def test_woo_dismiss_correction_naming_the_user_sets_owner_true(self, client, db_session, test_user):
        from tests.factories import auth_headers

        ctx = self._ctx_with_slot(db_session, test_user)
        commitment = self._woo(db_session, test_user, ctx)
        response = client.post(
            f"/api/commitments/{commitment.id}/dismiss", headers=auth_headers(test_user),
            json={"reasonCategory": "wrong_person", "correctedOwner": test_user.email},
        )
        assert response.status_code == 200
        db_session.refresh(ctx)
        slot = ctx.responsibilityAssessment["ownership"]["bob@acme.com"]
        assert slot["project_owner"] == test_user.email
        assert slot["user_is_owner"] is True
        assert slot["project_label"] == "Old project"  # untouched field carried over
        assert slot["source"] == "user"

    def test_correction_applies_whatever_the_dismiss_reason(self, client, db_session, test_user):
        """A project/owner edit rewires detection whatever reason was picked (Sep 2026: Jordan
        typed "Not the right project" as free text and the correction went ticket-only)."""
        from app.models import SuggestionFeedback
        from tests.factories import auth_headers

        ctx = self._ctx_with_slot(db_session, test_user)
        commitment = self._woo(db_session, test_user, ctx)
        response = client.post(
            f"/api/commitments/{commitment.id}/dismiss", headers=auth_headers(test_user),
            json={"reasonText": "Not the right project", "correctedProject": "New project", "correctedOwner": "Carol"},
        )
        assert response.status_code == 200
        row = db_session.query(SuggestionFeedback).filter(SuggestionFeedback.commitmentId == commitment.id).one()
        assert row.editDiff["projectOwner"] == {"before": "Bob", "after": "Carol"}
        db_session.refresh(ctx)
        slot = ctx.responsibilityAssessment["ownership"]["bob@acme.com"]
        assert slot["override"] == "user" and slot["project_label"] == "New project" and slot["thread_id"] == "thr-1"

    def test_dismiss_last_counterparty_record_prompts_context_check(
        self, client, db_session, test_user
    ):
        from app.models import OutputClass
        from tests.factories import auth_headers, make_commitment, make_context

        context = make_context(db_session, test_user, name="Acme Deal")
        commitment = make_commitment(
            db_session, test_user, context=context,
            output_class=OutputClass.counterparty_commitment,
            counterpartyEmailOrDomain="acme.com",
        )
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/dismiss", headers=auth_headers(test_user)
        )
        assert response.status_code == 200
        prompt = response.json().get("context_check_prompt")
        assert prompt and prompt["context_name"] == "Acme Deal"

        # counterparty dismissals route to the counterparty feedback pipeline
        from app.models import SuggestionFeedback
        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == commitment.id
        ).one()
        assert row.pipeline == "counterparty_v1"


class TestCompleteReopen:
    def _accepted(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user)
        db_session.commit()
        headers = auth_headers(test_user)
        assert client.post(f"/api/commitments/{commitment.id}/accept", headers=headers, json={}).status_code == 200
        return commitment, headers

    def test_manual_complete_cascades_to_task_with_undo_window(self, client, db_session, test_user):
        from app.models import CommitmentStatus, Task

        commitment, headers = self._accepted(client, db_session, test_user)

        response = client.post(f"/api/commitments/{commitment.id}/complete", headers=headers)
        assert response.status_code == 200

        db_session.refresh(commitment)
        assert commitment.status == CommitmentStatus.completed
        assert commitment.completedAt is not None
        assert commitment.closureChannel == "manual"

        task = db_session.query(Task).filter(Task.commitmentId == commitment.id).one()
        assert task.status.value == "completed"

        undo_until = datetime.fromisoformat(response.json()["undoUntil"])
        remaining = undo_until - datetime.now(timezone.utc)
        assert timedelta(hours=23) < remaining < timedelta(hours=25)

    def test_unknown_channel_rejected(self, client, db_session, test_user):
        commitment, headers = self._accepted(client, db_session, test_user)
        response = client.post(
            f"/api/commitments/{commitment.id}/complete", headers=headers,
            json={"channel": "carrier_pigeon"},
        )
        assert response.status_code == 400

    def test_reopen_within_window_restores_commitment_and_task(self, client, db_session, test_user):
        from app.models import CommitmentStatus, Task

        commitment, headers = self._accepted(client, db_session, test_user)
        assert client.post(f"/api/commitments/{commitment.id}/complete", headers=headers).status_code == 200

        response = client.post(f"/api/commitments/{commitment.id}/reopen", headers=headers)
        assert response.status_code == 200

        db_session.refresh(commitment)
        assert commitment.status == CommitmentStatus.pending  # was accepted pre-completion
        assert commitment.completedAt is None
        task = db_session.query(Task).filter(Task.commitmentId == commitment.id).one()
        assert task.status.value != "completed"

    def test_reopen_after_window_rejected(self, client, db_session, test_user):
        from app.models import CommitmentStatus
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(
            db_session, test_user,
            status=CommitmentStatus.completed,
            completedAt=datetime.now(timezone.utc) - timedelta(hours=25),
            closureChannel="manual",
        )
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/reopen", headers=auth_headers(test_user)
        )
        assert response.status_code == 400

    def test_reopen_with_reason_writes_completion_v1_undo_feedback(self, client, db_session, test_user):
        from app.models import FeedbackType, SuggestionFeedback

        commitment, headers = self._accepted(client, db_session, test_user)
        assert client.post(f"/api/commitments/{commitment.id}/complete", headers=headers).status_code == 200

        response = client.post(
            f"/api/commitments/{commitment.id}/reopen", headers=headers,
            json={"reasonCategory": "not_done", "reasonText": "still waiting on legal"},
        )
        assert response.status_code == 200

        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == commitment.id,
            SuggestionFeedback.feedbackType == FeedbackType.undo,
        ).one()
        assert row.pipeline == "completion_v1"
        assert row.reasonCategory == "not_done"

    def test_reopen_of_channel_closure_suppresses_artifact(self, client, db_session, test_user):
        """Undoing a Ch2 auto-close must permanently suppress that
        (artifact, channel) pair so a re-scan can't close it again."""
        import json

        commitment, headers = self._accepted(client, db_session, test_user)
        response = client.post(
            f"/api/commitments/{commitment.id}/complete", headers=headers,
            json={"channel": "outbound_match", "confidence": 0.92, "artifactId": "art-123"},
        )
        assert response.status_code == 200

        assert client.post(f"/api/commitments/{commitment.id}/reopen", headers=headers).status_code == 200

        db_session.refresh(commitment)
        suppressed = commitment.closureSuppressed or []
        assert suppressed, "expected the undone artifact to be recorded in closureSuppressed"
        assert "art-123" in json.dumps(suppressed)

    def _completion_feedback_rows(self, db_session, commitment):
        from app.models import SuggestionFeedback
        return db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == commitment.id,
            SuggestionFeedback.pipeline == "completion_v1",
        ).all()

    def test_report_missed_complete_files_false_negative_ticket(self, client, db_session, test_user):
        """'Already done — Togi missed this' + picked email => open dev ticket linked to
        the commitment, even though the picked email was never processed by Togi."""
        from app.models import FailureStage, FeedbackType

        commitment, headers = self._accepted(client, db_session, test_user)
        response = client.post(
            f"/api/commitments/{commitment.id}/complete", headers=headers,
            json={"channel": "manual", "artifactId": "gm-unscanned-1", "reportMissed": True},
        )
        assert response.status_code == 200

        (row,) = self._completion_feedback_rows(db_session, commitment)
        assert row.feedbackType == FeedbackType.false_negative
        assert row.reasonCategory == "missed_completion"
        assert "gm-unscanned-1" in row.reasonText
        assert row.failureStage == FailureStage.detection
        assert row.devStatus == "new"
        assert row.emailProcessedId is None  # unprocessed artifact is fine
        assert row.originalSuggestion["title"] == commitment.title

    def test_plain_manual_complete_files_no_ticket(self, client, db_session, test_user):
        commitment, headers = self._accepted(client, db_session, test_user)
        assert client.post(f"/api/commitments/{commitment.id}/complete", headers=headers).status_code == 200
        assert self._completion_feedback_rows(db_session, commitment) == []

    def test_reopen_of_auto_close_always_files_undo_ticket(self, client, db_session, test_user):
        """Undo on a Ch2 auto-close files an undo ticket even with no reason given."""
        from app.models import FeedbackType

        commitment, headers = self._accepted(client, db_session, test_user)
        assert client.post(
            f"/api/commitments/{commitment.id}/complete", headers=headers,
            json={"channel": "outbound_match", "confidence": 0.9, "artifactId": "art-9"},
        ).status_code == 200
        assert client.post(f"/api/commitments/{commitment.id}/reopen", headers=headers).status_code == 200

        (row,) = self._completion_feedback_rows(db_session, commitment)
        assert row.feedbackType == FeedbackType.undo
        assert row.reasonCategory is None
        assert row.devStatus == "new"

    def test_reopen_of_manual_close_without_reason_files_nothing(self, client, db_session, test_user):
        commitment, headers = self._accepted(client, db_session, test_user)
        assert client.post(f"/api/commitments/{commitment.id}/complete", headers=headers).status_code == 200
        assert client.post(f"/api/commitments/{commitment.id}/reopen", headers=headers).status_code == 200
        assert self._completion_feedback_rows(db_session, commitment) == []

    def test_report_missed_on_waiting_on_files_closure_v1_ticket(self, client, db_session, test_user):
        """'Already received — pick the email' on a waiting-on files the ticket under the
        WOO closure pipeline, not the user-commitment completion one."""
        from app.models import FeedbackType, OutputClass, SuggestionFeedback
        from tests.factories import auth_headers, make_commitment

        woo = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment, counterpartyName="Bob",
        )
        db_session.commit()
        response = client.post(
            f"/api/commitments/{woo.id}/complete", headers=auth_headers(test_user),
            json={"channel": "manual", "artifactId": "gm-3", "reportMissed": True},
        )
        assert response.status_code == 200
        row = db_session.query(SuggestionFeedback).filter(SuggestionFeedback.commitmentId == woo.id).one()
        assert row.feedbackType == FeedbackType.false_negative
        assert row.pipeline == "closure_v1"
        assert row.reasonCategory == "missed_completion"
        # The waiting-on is closed through the closure state machine, not only status.
        db_session.refresh(woo)
        assert woo.status.value == "completed"
        assert woo.closureReason == "user_marked_fulfilled"
        assert woo.closureEngagementState == "confirmed"
        assert woo.closureChannel == "user_action"


class TestManualAdds:
    def test_waiting_on_manual_add_files_counterparty_ticket(self, client, db_session, test_user):
        """Manual WOO add = Togi missed it → open counterparty_v1 ticket linked to the new
        record, even when the picked email was never processed by Togi."""
        from app.models import FeedbackType, SuggestionFeedback
        from tests.factories import auth_headers

        response = client.post(
            "/api/commitments/waiting-on", headers=auth_headers(test_user),
            json={
                "title": "send the signed NDA", "counterpartyName": "Bob",
                "counterpartyEmail": "bob@acme.com", "messageId": "18f1a2b3c4d5e6f7", "threadId": "18f1a2b3c4d5e6f0",
            },
        )
        assert response.status_code == 201
        cid = response.json()["commitment"]["id"]
        row = db_session.query(SuggestionFeedback).filter(SuggestionFeedback.commitmentId == cid).one()
        assert row.feedbackType == FeedbackType.false_negative
        assert row.pipeline == "counterparty_v1"
        assert row.reasonCategory == "manual_woo_add"
        assert row.devStatus == "new"
        assert row.emailProcessedId is None
        assert row.originalSuggestion["title"] == "send the signed NDA"

    def test_from_email_creates_accepted_commitment_and_task(self, client, db_session, test_user):
        from app.models import Commitment, CounterpartyKind, OutputClass, Task
        from tests.factories import auth_headers

        response = client.post(
            "/api/commitments/from-email",
            headers=auth_headers(test_user),
            json={
                "gmailMessageId": "abc999f",
                "threadId": "abc999f",
                "title": "Send datasheet to Priya",
                "counterpartyName": "Priya",
                "counterpartyEmailOrDomain": "priya@acme.com",
            },
        )
        assert response.status_code == 201

        commitment = db_session.query(Commitment).filter(
            Commitment.userId == test_user.id,
            Commitment.title == "Send datasheet to Priya",
        ).one()
        assert commitment.outputClass == OutputClass.user_commitment
        assert commitment.acceptedAt is not None
        assert commitment.counterpartyKind == CounterpartyKind.external
        assert db_session.query(Task).filter(Task.commitmentId == commitment.id).count() == 1

    def test_from_email_requires_title(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            "/api/commitments/from-email",
            headers=auth_headers(test_user),
            json={"gmailMessageId": "abc999f", "title": "   "},
        )
        assert response.status_code == 400

    def test_waiting_on_creates_counterparty_commitment(self, client, db_session, test_user):
        from app.models import Commitment, CommitmentDirection, OutputClass, Task
        from tests.factories import auth_headers

        response = client.post(
            "/api/commitments/waiting-on",
            headers=auth_headers(test_user),
            json={"title": "Confirm the PO number", "counterpartyName": "John Smith",
                  "counterpartyEmail": "john@acme.com"},
        )
        assert response.status_code == 201

        commitment = db_session.query(Commitment).filter(
            Commitment.userId == test_user.id,
            Commitment.title == "Confirm the PO number",
        ).one()
        assert commitment.outputClass == OutputClass.counterparty_commitment
        assert commitment.direction == CommitmentDirection.received
        assert commitment.acceptedAt is not None

        task = db_session.query(Task).filter(Task.commitmentId == commitment.id).one()
        assert isinstance(task.flags, dict)  # awaiting task carries a blocker dict
        assert task.flags.get("blocker", {}).get("personName") == "John Smith"


class TestMergeSplit:
    def _mergeable_pair(self, db_session, test_user):
        from tests.factories import make_commitment

        common = dict(sourceThreadId="feed123", counterpartyEmailOrDomain="acme.com",
                      sourceType="email", sourceId="feed123")
        a = make_commitment(db_session, test_user, title="Send quote", **common)
        b = make_commitment(db_session, test_user, title="Send datasheet", **common)
        db_session.commit()
        return a, b

    def test_merge_then_split_round_trip(self, client, db_session, test_user):
        from unittest.mock import patch

        from app.models import Commitment, CompositionOrigin
        from tests.factories import auth_headers

        a, b = self._mergeable_pair(db_session, test_user)
        headers = auth_headers(test_user)

        # merge calls the LLM description synthesizer — keep the test hermetic
        # (without the patch it still works via the synthesizer's fallback path).
        from app.services.detection.description_synthesizer import DescriptionResult

        with patch(
            "app.services.detection.description_synthesizer.synthesize_description",
            return_value=DescriptionResult(
                description="Send quote and datasheet", source="llm", model_name="fixture"
            ),
        ):
            merge = client.post(
                "/api/commitments/merge", headers=headers,
                json={"commitment_ids": [str(a.id), str(b.id)]},
            )
        assert merge.status_code == 200
        merged_id = merge.json()["id"]

        merged = db_session.query(Commitment).filter(Commitment.id == merged_id).one()
        assert merged.compositionOrigin == CompositionOrigin.manual_merge
        assert len(merged.atomicRecord or []) == 2

        split = client.post(f"/api/commitments/{merged_id}/split", headers=headers)
        assert split.status_code == 200
        assert len(split.json()) == 2

        recreated = db_session.query(Commitment).filter(
            Commitment.userId == test_user.id,
            Commitment.compositionOrigin == CompositionOrigin.single_atomic,
            Commitment.title.in_(["Send quote", "Send datasheet"]),
            Commitment.dismissedAt.is_(None),
            Commitment.id.notin_([a.id, b.id]),
        ).all()
        assert {c.title for c in recreated} == {"Send quote", "Send datasheet"}

        db_session.refresh(merged)
        assert merged.expiryReason == "superseded_by_split"

    def test_merge_across_threads_rejected(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment

        a = make_commitment(db_session, test_user, sourceThreadId="aaa111",
                            counterpartyEmailOrDomain="acme.com")
        b = make_commitment(db_session, test_user, sourceThreadId="bbb222",
                            counterpartyEmailOrDomain="acme.com")
        db_session.commit()

        response = client.post(
            "/api/commitments/merge", headers=auth_headers(test_user),
            json={"commitment_ids": [str(a.id), str(b.id)]},
        )
        assert response.status_code == 400

    def test_split_single_atomic_rejected(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment

        commitment = make_commitment(db_session, test_user)
        db_session.commit()

        response = client.post(
            f"/api/commitments/{commitment.id}/split", headers=auth_headers(test_user)
        )
        assert response.status_code == 400


class TestManualAddThreadResolution:
    """FB-550: a manual add with no threadId or a 'thread-a:r<n>' id must store the
    scanned thread's hex id, or the thread-scoped sidebar feed never shows it."""

    MSG = "18f2a3b4c5d6e7f8"
    THREAD = "18f2a3b4c5d60000"

    def _seed(self, db_session, test_user):
        from app.models import EmailProcessed
        db_session.add(EmailProcessed(userId=test_user.id, emailId=self.MSG, threadId=self.THREAD,
                                      subject="s", from_=test_user.email, kind="inbound"))
        db_session.commit()

    @pytest.mark.parametrize("client_thread", [None, "thread-a:r5"])
    def test_falls_back_to_scanned_thread(self, db_session, test_user, client_thread):
        from app.routes.commitments._shared import resolve_source_thread_id
        self._seed(db_session, test_user)
        assert resolve_source_thread_id(db_session, test_user.id, self.MSG, client_thread) == self.THREAD

    def test_client_hex_thread_wins(self, db_session, test_user):
        from app.routes.commitments._shared import resolve_source_thread_id
        self._seed(db_session, test_user)
        assert resolve_source_thread_id(db_session, test_user.id, self.MSG, "18f2a3b4c5d6ffff") == "18f2a3b4c5d6ffff"
