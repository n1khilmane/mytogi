"""Tests for the Counterparty Commitment Prioritization dashboard
(app/routes/counterparty_dashboard.py, mounted at /api/counterparty-dashboard).

Covers: the scored dashboard list, the two-segment review queue, confirm/dismiss
tier actions (+ their SuggestionFeedback writes), and the WOO Responsibility Gate
suppressed-review + restore surface (Gate A context-level, Gate B record-level).
"""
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


class TestDashboardList:
    """GET /api/counterparty-dashboard."""

    def test_returns_open_counterparty_commitments_grouped_by_context(
        self, client, db_session, test_user
    ):
        from app.models import CommitmentStatus, OutputClass, RelevanceTier
        from tests.factories import auth_headers, make_commitment, make_context

        context = make_context(db_session, test_user, name="Acme Renewal")
        commitment = make_commitment(
            db_session, test_user, context=context,
            title="Waiting on signed order form",
            description="Waiting on Acme to send back the signed order form",
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.high.value,
            counterpartyName="Jane Doe",
            counterpartyEmailOrDomain="jane@acme.com",
        )
        db_session.commit()

        response = client.get("/api/counterparty-dashboard", headers=auth_headers(test_user))

        assert response.status_code == 200
        body = response.json()
        all_cards = body["cards"] + body["low_urgency_cards"]
        assert len(all_cards) == 1
        card = all_cards[0]
        assert card["context_id"] == str(context.id)
        assert card["lead_record"]["id"] == str(commitment.id)
        assert card["lead_record"]["actor_name"] == "Jane Doe"
        assert body["badge_counts"]["review_queue_medium_confidence"] == 0

    def test_requires_authentication(self, client):
        for url in (
            "/api/counterparty-dashboard",
            "/api/counterparty-dashboard/review-queue",
            "/api/counterparty-dashboard/suppressed",
        ):
            response = client.get(url)
            assert response.status_code in (401, 403), url


class TestReviewQueue:
    """GET /api/counterparty-dashboard/review-queue."""

    def test_medium_confidence_segment_returns_medium_active_records(
        self, client, db_session, test_user
    ):
        from app.models import CommitmentStatus, OutputClass, RelevanceTier
        from tests.factories import auth_headers, make_commitment

        included = make_commitment(
            db_session, test_user,
            title="Medium confidence WOO",
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.medium_active.value,
        )
        excluded_high = make_commitment(
            db_session, test_user,
            title="High confidence WOO",
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.high.value,
        )
        db_session.commit()

        response = client.get(
            "/api/counterparty-dashboard/review-queue?segment=medium_confidence",
            headers=auth_headers(test_user),
        )

        assert response.status_code == 200
        body = response.json()
        ids = [item["id"] for item in body["items"]]
        assert str(included.id) in ids
        assert str(excluded_high.id) not in ids
        assert body["total"] == 1
        assert body["segment"] == "medium_confidence"

    def test_no_detection_segment_returns_no_detection_contexts(
        self, client, db_session, test_user
    ):
        from app.models import ContextActiveState
        from tests.factories import auth_headers, make_context

        nd_context = make_context(
            db_session, test_user, name="No detection deal",
            isNoDetection=True, activeState=ContextActiveState.active.value,
        )
        normal_context = make_context(
            db_session, test_user, name="Normal deal", isNoDetection=False,
        )
        db_session.commit()

        response = client.get(
            "/api/counterparty-dashboard/review-queue?segment=no_detection",
            headers=auth_headers(test_user),
        )

        assert response.status_code == 200
        body = response.json()
        ids = [item["context_id"] for item in body["items"]]
        assert str(nd_context.id) in ids
        assert str(normal_context.id) not in ids


class TestConfirmRecord:
    """POST /api/counterparty-dashboard/review-queue/{record_id}/confirm."""

    def test_confirm_promotes_tier_and_logs_feedback(self, client, db_session, test_user):
        from app.models import (
            Commitment,
            CommitmentStatus,
            FeedbackType,
            OutputClass,
            RelevanceTier,
            SuggestionFeedback,
        )
        from tests.factories import auth_headers, make_commitment

        record = make_commitment(
            db_session, test_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.medium_active.value,
            decayDayCount=5,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-dashboard/review-queue/{record.id}/confirm",
            headers=auth_headers(test_user),
        )

        assert response.status_code == 200
        assert response.json()["relevance_tier"] == "high"

        db_session.expire_all()
        updated = db_session.query(Commitment).filter(Commitment.id == record.id).one()
        assert updated.relevanceTier == "high"
        assert updated.decayDayCount == 0
        assert updated.engagementResetAt is not None

        feedback = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == record.id,
            SuggestionFeedback.feedbackType == FeedbackType.confirm,
        ).one()
        assert feedback.pipeline == "counterparty_v1"

    def test_confirm_404_unknown_record(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/counterparty-dashboard/review-queue/{uuid4()}/confirm",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 404


class TestDismissRecord:
    """POST /api/counterparty-dashboard/review-queue/{record_id}/dismiss."""

    def test_dismiss_marks_dismissed_and_logs_feedback(self, client, db_session, test_user):
        from app.models import (
            Commitment,
            CommitmentStatus,
            FeedbackType,
            OutputClass,
            RelevanceTier,
            SuggestionFeedback,
        )
        from tests.factories import auth_headers, make_commitment

        record = make_commitment(
            db_session, test_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.medium_active.value,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-dashboard/review-queue/{record.id}/dismiss",
            headers=auth_headers(test_user),
        )

        assert response.status_code == 200
        assert response.json()["status"] == "dismissed"

        db_session.expire_all()
        updated = db_session.query(Commitment).filter(Commitment.id == record.id).one()
        assert updated.status == CommitmentStatus.dismissed
        assert updated.dismissedAt is not None

        feedback = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == record.id,
            SuggestionFeedback.feedbackType == FeedbackType.dismiss,
        ).one()
        assert feedback.reasonCategory == "review_queue_dismiss"
        assert feedback.pipeline == "counterparty_v1"

    def test_dismiss_404_for_other_users_record(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass, RelevanceTier
        from tests.factories import auth_headers, make_commitment, make_user

        other_user = make_user(db_session)
        other_record = make_commitment(
            db_session, other_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.medium_active.value,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-dashboard/review-queue/{other_record.id}/dismiss",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 404


class TestSuppressed:
    """GET /api/counterparty-dashboard/suppressed."""

    def test_returns_gate_b_suppressed_records(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass, RelevanceTier
        from tests.factories import auth_headers, make_commitment

        suppressed = make_commitment(
            db_session, test_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.low_relevance.value,
            suppressedByGate="dependency",
        )
        not_suppressed = make_commitment(
            db_session, test_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.high.value,
        )
        db_session.commit()

        response = client.get(
            "/api/counterparty-dashboard/suppressed", headers=auth_headers(test_user)
        )

        assert response.status_code == 200
        body = response.json()
        ids = [r["id"] for r in body["records"]]
        assert str(suppressed.id) in ids
        assert str(not_suppressed.id) not in ids
        match = next(r for r in body["records"] if r["id"] == str(suppressed.id))
        assert match["suppressed_by_gate"] == "dependency"

    def test_returns_gate_a_suppressed_contexts_respecting_threshold_and_override(
        self, client, db_session, test_user
    ):
        from tests.factories import auth_headers, make_context

        included = make_context(
            db_session, test_user, name="Someone else's deal",
            responsibilityAssessment={
                "decision": "other", "confidence": 0.9, "reasoning": "not mine",
            },
        )
        below_threshold = make_context(
            db_session, test_user, name="Low confidence other",
            responsibilityAssessment={
                "decision": "other", "confidence": 0.5, "reasoning": "maybe",
            },
        )
        overridden = make_context(
            db_session, test_user, name="User restored",
            responsibilityAssessment={
                "decision": "other", "confidence": 0.95, "reasoning": "x",
                "override": "user",
            },
        )
        db_session.commit()

        response = client.get(
            "/api/counterparty-dashboard/suppressed", headers=auth_headers(test_user)
        )

        assert response.status_code == 200
        ctx_ids = [c["context_id"] for c in response.json()["contexts"]]
        assert str(included.id) in ctx_ids
        assert str(below_threshold.id) not in ctx_ids
        assert str(overridden.id) not in ctx_ids


class TestRestoreSuppressed:
    """POST /api/counterparty-dashboard/suppressed/{record_id}/restore."""

    def test_restore_promotes_tier_and_logs_false_negative(self, client, db_session, test_user):
        from app.models import (
            Commitment,
            CommitmentStatus,
            FeedbackType,
            OutputClass,
            RelevanceTier,
            SuggestionFeedback,
        )
        from tests.factories import auth_headers, make_commitment

        record = make_commitment(
            db_session, test_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.low_relevance.value,
            suppressedByGate="dependency",
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-dashboard/suppressed/{record.id}/restore",
            headers=auth_headers(test_user),
        )

        assert response.status_code == 200
        assert response.json()["relevance_tier"] == "high"

        db_session.expire_all()
        updated = db_session.query(Commitment).filter(Commitment.id == record.id).one()
        assert updated.suppressedByGate is None
        assert updated.relevanceTier == "high"

        feedback = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == record.id,
            SuggestionFeedback.feedbackType == FeedbackType.false_negative,
        ).one()
        assert feedback.reasonCategory == "woo_gate_over_suppressed_dependency"

    def test_restore_404_when_not_suppressed(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass, RelevanceTier
        from tests.factories import auth_headers, make_commitment

        record = make_commitment(
            db_session, test_user,
            output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
            relevanceTier=RelevanceTier.high.value,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-dashboard/suppressed/{record.id}/restore",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 404
