"""Tests for feedback capture + model-replay API routes
(app/routes/feedback.py, mounted at /api/feedback).

Covers: false-negative reporting, the team-wide feedback dashboard list, the
replay-model whitelist, and the replay endpoint that re-runs a captured
production prompt against an alternate Gemini model. Replay tests mock
app.routes.feedback._generate — no real LLM calls, no network.
"""
from unittest.mock import patch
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


class TestFalseNegative:
    """POST /api/feedback/false-negative."""

    def test_creates_feedback_row_for_email(self, client, db_session, test_user):
        from app.models import SuggestionFeedback
        from tests.factories import auth_headers, make_email_processed

        email = make_email_processed(db_session, test_user)
        db_session.commit()

        response = client.post(
            "/api/feedback/false-negative",
            headers=auth_headers(test_user),
            json={
                "emailProcessedId": str(email.id),
                "reasonCategory": "missed_deadline",
                "reasonText": "Togi missed the follow-up ask in this thread",
                "pipeline": "counterparty_v1",
            },
        )

        assert response.status_code == 200
        body = response.json()
        assert body["feedbackType"] == "false_negative"

        row = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.id == body["id"]
        ).one()
        assert row.emailProcessedId == email.id
        assert row.pipeline == "counterparty_v1"

    def test_400_when_not_exactly_one_reference(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            "/api/feedback/false-negative",
            headers=auth_headers(test_user),
            json={
                "reasonCategory": "missed_deadline",
                "reasonText": "no reference given at all",
            },
        )
        assert response.status_code == 400


class TestDashboard:
    """GET /api/feedback/dashboard — team-wide, filterable by userId/flow."""

    def test_lists_rows_with_user_and_flow_filters(self, client, db_session, test_user):
        from app.models import FeedbackType, SuggestionFeedback
        from tests.factories import auth_headers

        db_session.add(SuggestionFeedback(
            userId=test_user.id,
            feedbackType=FeedbackType.dismiss,
            pipeline="commitment_v1",
            reasonCategory="not_relevant",
        ))
        db_session.add(SuggestionFeedback(
            userId=test_user.id,
            feedbackType=FeedbackType.confirm,
            pipeline="counterparty_v1",
            reasonCategory="confirmed",
        ))
        db_session.commit()

        response = client.get(
            f"/api/feedback/dashboard?userId={test_user.id}",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 2
        assert len(body["rows"]) == 2

        flow_response = client.get(
            f"/api/feedback/dashboard?userId={test_user.id}&flow=waiting_on",
            headers=auth_headers(test_user),
        )
        assert flow_response.status_code == 200
        flow_body = flow_response.json()
        assert flow_body["total"] == 1
        assert flow_body["rows"][0]["pipeline"] == "counterparty_v1"


class TestReplayModels:
    """GET /api/feedback/replay/models."""

    def test_returns_allowed_model_list(self, client, test_user):
        from app.services.ai.gemini import ALLOWED_REPLAY_MODELS
        from tests.factories import auth_headers

        response = client.get("/api/feedback/replay/models", headers=auth_headers(test_user))
        assert response.status_code == 200
        assert response.json()["models"] == list(ALLOWED_REPLAY_MODELS)


class TestReplay:
    """POST /api/feedback/{feedback_id}/replay — re-run a captured prompt on another model."""

    def _setup_feedback_with_parent_invocation(self, db_session, test_user):
        from app.models import FeedbackType, SuggestionFeedback
        from tests.factories import make_email_processed, make_model_invocation

        email = make_email_processed(db_session, test_user)
        parent = make_model_invocation(
            db_session, test_user,
            call_site="detect_commitments",
            prompt_text="PRODUCTION PROMPT",
            response_text='{"commitments": []}',
            emailProcessedId=email.id,
            runType="production",
            modelName="gemini-2.5-flash",
        )
        feedback = SuggestionFeedback(
            userId=test_user.id,
            feedbackType=FeedbackType.false_negative,
            emailProcessedId=email.id,
            pipeline="commitment_v1",
            reasonCategory="missed_it",
        )
        db_session.add(feedback)
        db_session.commit()
        return feedback, parent

    def test_replay_creates_new_invocation_with_parent_linkage(
        self, client, db_session, test_user
    ):
        from app.models import ModelInvocation
        from app.services.ai.invocation_capture import GenerateResult
        from tests.factories import auth_headers

        feedback, parent = self._setup_feedback_with_parent_invocation(db_session, test_user)

        canned = GenerateResult(
            text='{"commitments": []}',
            latency_ms=120,
            model_name="gemini-2.5-pro",
            prompt_tokens=42,
            response_tokens=7,
        )
        with patch("app.routes.feedback._generate", return_value=canned) as mock_generate:
            response = client.post(
                f"/api/feedback/{feedback.id}/replay",
                headers=auth_headers(test_user),
                json={"model": "gemini-2.5-pro"},
            )

        assert response.status_code == 200
        mock_generate.assert_called_once()
        body = response.json()
        assert body["invocation"]["runType"] == "manual_replay"
        assert body["invocation"]["modelName"] == "gemini-2.5-pro"
        assert body["parsed"] == {"commitments": []}

        db_session.expire_all()
        new_rows = db_session.query(ModelInvocation).filter(
            ModelInvocation.parentInvocationId == parent.id,
        ).all()
        assert len(new_rows) == 1
        assert new_rows[0].runType == "manual_replay"
        assert new_rows[0].runType != "production"

    def test_replay_404_unknown_feedback(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/feedback/{uuid4()}/replay",
            headers=auth_headers(test_user),
            json={"model": "gemini-2.5-pro"},
        )
        assert response.status_code == 404

    def test_replay_400_disallowed_model(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/feedback/{uuid4()}/replay",
            headers=auth_headers(test_user),
            json={"model": "not-a-real-model"},
        )
        assert response.status_code == 400
