"""Feature filter (`flow`, from pipeline) and team-set `area` tag on feedback tickets."""
import pytest

from app.models import FeedbackEvent, FeedbackType, SuggestionFeedback


def _h(user):
    from tests.factories import token_for
    return {"Authorization": f"Bearer {token_for(user)}"}


def _system_row(db, user, pipeline, area=None):
    fb = SuggestionFeedback(userId=user.id, feedbackType=FeedbackType.dismiss, pipeline=pipeline,
                            reasonCategory="not_a_commitment", area=area)
    db.add(fb)
    db.commit()
    return str(fb.id)


def _ids(client, user, **params):
    r = client.get("/api/feedback/dashboard", headers=_h(user), params=params)
    assert r.status_code == 200
    return {row["id"] for row in r.json()["rows"]}


class TestFlowFilter:
    def test_each_feature_maps_to_one_pipeline(self, client, db_session, test_user):
        ids = {p: _system_row(db_session, test_user, p)
               for p in ("commitment_v1", "completion_v1", "counterparty_v1", "closure_v1")}
        manual = client.post("/api/feedback/manual", headers=_h(test_user),
                             json={"title": "x", "ticketType": "ui"}).json()["id"]
        assert _ids(client, test_user, flow="commitments") == {ids["commitment_v1"]}
        assert _ids(client, test_user, flow="completions") == {ids["completion_v1"]}
        assert _ids(client, test_user, flow="waiting_on") == {ids["counterparty_v1"]}
        assert _ids(client, test_user, flow="closure") == {ids["closure_v1"]}
        assert _ids(client, test_user, flow="manual") == {manual}


class TestArea:
    def test_manual_ticket_gets_area_from_type(self, client, db_session, test_user):
        row = client.post("/api/feedback/manual", headers=_h(test_user),
                          json={"title": "x", "ticketType": "backend"}).json()
        assert row["area"] == "backend"
        client.patch(f"/api/feedback/{row['id']}", headers=_h(test_user), json={"ticketType": "ui"})
        assert db_session.get(SuggestionFeedback, row["id"]).area == "ui"

    def test_type_flip_keeps_triaged_area(self, client, db_session, test_user):
        h = _h(test_user)
        fid = client.post("/api/feedback/manual", headers=h, json={"title": "x", "ticketType": "ui"}).json()["id"]
        client.patch(f"/api/feedback/{fid}", headers=h, json={"area": "detection"})
        client.patch(f"/api/feedback/{fid}", headers=h, json={"ticketType": "backend"})
        db_session.expire_all()
        assert db_session.get(SuggestionFeedback, fid).area == "detection"

    @pytest.mark.parametrize("params", [{"flow": "bogus"}, {"area": "infra"}])
    def test_unknown_filter_values_422(self, client, test_user, params):
        assert client.get("/api/feedback/dashboard", headers=_h(test_user), params=params).status_code == 422

    def test_set_clear_and_log(self, client, db_session, test_user):
        h = _h(test_user)
        fid = _system_row(db_session, test_user, "commitment_v1")
        assert client.patch(f"/api/feedback/{fid}", headers=h, json={"area": "detection"}).status_code == 200
        assert client.patch(f"/api/feedback/{fid}", headers=h, json={"area": None}).status_code == 200
        ev = [(e.kind, e.fromValue, e.toValue) for e in
              db_session.query(FeedbackEvent).filter(FeedbackEvent.feedbackId == fid).order_by(FeedbackEvent.createdAt)]
        assert ev == [("area", None, "detection"), ("area", "detection", None)]

    @pytest.mark.parametrize("bad", ["infra", ""])
    def test_rejects_unknown_area(self, client, db_session, test_user, bad):
        fid = _system_row(db_session, test_user, "commitment_v1")
        assert client.patch(f"/api/feedback/{fid}", headers=_h(test_user), json={"area": bad}).status_code == 422

    def test_filter_by_area_and_untagged(self, client, db_session, test_user):
        ui = _system_row(db_session, test_user, "commitment_v1", area="ui")
        untagged = _system_row(db_session, test_user, "completion_v1")
        assert _ids(client, test_user, area="ui") == {ui}
        assert _ids(client, test_user, area="none") == {untagged}
