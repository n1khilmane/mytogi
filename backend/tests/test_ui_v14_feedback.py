"""Rollout 06: POST /api/feedback/field-change — one generic edit-feedback write,
coalesced with other edits on the same commitment inside the 60-minute window."""
import pytest

from app.config import settings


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


class TestFieldChange:
    def test_404_while_flag_off(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", False)
        c = make_commitment(db_session, test_user)
        db_session.commit()
        resp = client.post("/api/feedback/field-change", headers=auth_headers(test_user),
                           json={"commitmentId": str(c.id), "field": "placement", "before": None, "after": 3})
        assert resp.status_code == 404

    def test_writes_then_coalesces(self, client, db_session, test_user, monkeypatch):
        from app.models import FeedbackType, SuggestionFeedback
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(db_session, test_user)
        db_session.commit()
        h = auth_headers(test_user)
        r1 = client.post("/api/feedback/field-change", headers=h,
                         json={"commitmentId": str(c.id), "field": "placement", "before": None, "after": 3})
        assert r1.status_code == 200, r1.text
        assert r1.json()["feedbackType"] == "edit"
        r2 = client.post("/api/feedback/field-change", headers=h,
                         json={"commitmentId": str(c.id), "field": "placement", "before": 3, "after": 1})
        assert r2.status_code == 200
        assert r2.json()["id"] == r1.json()["id"]  # merged into the same row

        rows = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == c.id, SuggestionFeedback.feedbackType == FeedbackType.edit,
        ).all()
        assert len(rows) == 1
        assert rows[0].editDiff["placement"] == {"before": None, "after": 1}
        assert rows[0].pipeline == "commitment_v1"

    def test_unknown_commitment_404(self, client, db_session, test_user, monkeypatch):
        import uuid

        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        resp = client.post("/api/feedback/field-change", headers=auth_headers(test_user),
                           json={"commitmentId": str(uuid.uuid4()), "field": "placement", "after": 1})
        assert resp.status_code == 404
