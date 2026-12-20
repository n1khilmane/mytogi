"""Project Architecture P7: read API, end to end through the real shadow pipeline
(people sync → capture → projector → read model). Worked example 1 and 4 shapes."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.models import OutputClass, UserOrgChart
from app.routes import architecture as routes
from app.services.architecture import capture, people
from app.services.architecture.projector import project_user
from tests.factories import auth_headers, make_commitment, make_context, make_user

NOW = datetime.now(timezone.utc)
CHART = [
    {"name": "Jordan", "email": "jordan@lumen.test", "title": "CEO", "dept": "Management"},
    {"name": "Steffen", "email": "steffen@lumen.test", "title": "Controller", "dept": "Finance",
     "managerEmail": "jordan@lumen.test"},
    {"name": "Colin", "email": "colin@lumen.test", "title": "Sales Operations", "dept": "Sales Ops",
     "managerEmail": "jordan@lumen.test"},
    {"name": "Jenna", "email": "jenna@lumen.test", "title": "TSE", "dept": "Sales", "managerEmail": "jordan@lumen.test"},
    {"name": "Irina", "email": "irina@lumen.test", "title": "TSE", "dept": "Sales", "managerEmail": "jordan@lumen.test"},
]


@pytest.fixture(autouse=True)
def flags_on():
    with patch.object(routes.settings, "ARCHITECTURE_API_ENABLED", True), \
            patch.object(capture.settings, "ARCHITECTURE_SHADOW_ENABLED", True):
        yield


def _user_with_chart(db, email, name):
    user = make_user(db, email=email, org_domains=["lumen.test"], name=name)
    db.add(UserOrgChart(userId=user.id, sourceFormat="json", members=CHART, memberCount=len(CHART)))
    db.flush()
    people.sync_people(db, user)
    return user


def _due(days):
    return {"explicit_deadline": (NOW + timedelta(days=days)).isoformat()}


class TestFlag:
    def test_off_is_404(self, client, db_session):
        user = make_user(db_session)
        with patch.object(routes.settings, "ARCHITECTURE_API_ENABLED", False):
            assert client.get("/api/architecture/commitments", headers=auth_headers(user)).status_code == 404

    def test_empty_before_shadow_ran(self, client, db_session):
        user = make_user(db_session)
        assert client.get("/api/architecture/commitments", headers=auth_headers(user)).json() == []
        assert client.get("/api/architecture/stats", headers=auth_headers(user)).json()["projected"] == 0


class TestOptiSupplyChain:
    """Jordan owes OptiSupply an answer and is waiting on Steffen (Finance)."""

    def _setup(self, db):
        jordan = _user_with_chart(db, "jordan@lumen.test", "Jordan")
        ctx = make_context(db, jordan, name="OptiSupply")
        confirm = make_commitment(
            db, jordan, context=ctx, title="Confirm 2027 TT20 terms", counterpartyEmailOrDomain="purchasing@optics-supply.example",
            sourceSender="purchasing@optics-supply.example", deadlines=_due(10), createdAt=NOW - timedelta(days=2),
            acceptedAt=NOW - timedelta(days=2), mode="Decide",
        )
        ask = make_commitment(
            db, jordan, context=ctx, title="Confirm tier thresholds", output_class=OutputClass.counterparty_commitment,
            counterpartyEmailOrDomain="steffen@lumen.test", sourceSender="jordan@lumen.test",
            deadlines=_due(5), createdAt=NOW - timedelta(days=1),
        )
        project_user(db, jordan)
        return jordan, confirm, ask

    def test_views(self, client, db_session):
        jordan, confirm, ask = self._setup(db_session)
        h = auth_headers(jordan)
        assert client.get("/api/architecture/commitments", headers=h).json() == []  # blocked → off My commitments
        [item] = client.get("/api/architecture/waiting", headers=h).json()
        assert item["waitingOn"]["id"] == str(ask.id) and item["unlocks"]["id"] == str(confirm.id)
        assert item["waitingOn"]["holder"]["email"] == "steffen@lumen.test"
        [initiative] = client.get("/api/architecture/initiatives", headers=h).json()
        assert initiative["name"] == "OptiSupply" and initiative["isNew"] is True
        assert initiative["statusText"] == "waiting on another team (Steffen), then me"
        detail = client.get(f"/api/architecture/initiatives/{initiative['id']}", headers=h).json()
        assert {c["id"] for c in detail["commitments"]} == {str(confirm.id), str(ask.id)}
        stats = client.get("/api/architecture/stats", headers=h).json()
        assert (stats["projected"], stats["withInitiative"], stats["waitingOnProposed"]) == (2, 2, 1)

    def test_other_users_initiative_is_404(self, client, db_session):
        jordan, _, _ = self._setup(db_session)
        [initiative] = client.get("/api/architecture/initiatives", headers=auth_headers(jordan)).json()
        other = make_user(db_session)
        assert client.get(f"/api/architecture/initiatives/{initiative['id']}", headers=auth_headers(other)).status_code == 404


class TestFanOut:
    def test_progress_and_manager_view(self, client, db_session):
        colin = _user_with_chart(db_session, "colin@lumen.test", "Colin")
        ctx = make_context(db_session, colin, name="Weekly pipeline review")
        pack = make_commitment(db_session, colin, context=ctx, title="Review pack", deadlines=_due(2),
                               sourceSender="jordan@lumen.test", createdAt=NOW - timedelta(days=3))
        capture.capture_message(db_session, user_id=colin.id, message_id="m-fan", thread_id="t", direction="sent",
                                headers=[{"name": "From", "value": "colin@lumen.test"},
                                         {"name": "To", "value": "jenna@lumen.test, irina@lumen.test"}])
        for tse in ("jenna", "irina"):
            make_commitment(db_session, colin, context=ctx, title=f"{tse}: update HubSpot", sourceId="m-fan",
                            output_class=OutputClass.counterparty_commitment, deadlines=_due(1),
                            counterpartyEmailOrDomain=f"{tse}@lumen.test", sourceSender="colin@lumen.test",
                            createdAt=NOW - timedelta(days=1))
        project_user(db_session, colin)

        h = auth_headers(colin)
        waiting = client.get("/api/architecture/waiting", headers=h).json()
        [fan] = [w for w in waiting if w["waitingOn"]["isFanOut"]]
        assert fan["progress"]["done"] == 0 and fan["progress"]["total"] == 2
        assert fan["unlocks"]["id"] == str(pack.id)
        [initiative] = client.get("/api/architecture/initiatives", headers=h).json()
        assert initiative["statusText"] == "waiting on my team (Jenna, Irina), then me"

        jordan = _user_with_chart(db_session, "jordan@lumen.test", "Jordan")
        managed = client.get("/api/architecture/manager", headers=auth_headers(jordan)).json()
        assert [(m["name"], m["ownerUser"]["name"]) for m in managed] == [("Weekly pipeline review", "Colin")]
        outsider = make_user(db_session, email="x@other.test")
        assert client.get("/api/architecture/manager", headers=auth_headers(outsider)).json() == []


class TestManagerConsent:
    def _report_with_open_initiative(self, db, chart):
        colin = make_user(db, email="colin@lumen.test", org_domains=["lumen.test"], name="Colin")
        db.add(UserOrgChart(userId=colin.id, sourceFormat="json", members=chart, memberCount=len(chart)))
        db.flush()
        people.sync_people(db, colin)
        ctx = make_context(db, colin, name="Weekly pipeline review")
        make_commitment(db, colin, context=ctx, sourceSender="jordan@lumen.test", deadlines=_due(2))
        project_user(db, colin)
        return colin

    def test_report_must_confirm_the_reporting_line(self, client, db_session):
        no_manager = [dict(m, managerEmail=None) for m in CHART]  # Colin's own chart: reports to nobody
        self._report_with_open_initiative(db_session, no_manager)
        jordan = _user_with_chart(db_session, "jordan@lumen.test", "Jordan")
        assert client.get("/api/architecture/manager", headers=auth_headers(jordan)).json() == []

    def test_other_org_never_visible(self, client, db_session):
        self._report_with_open_initiative(db_session, CHART)
        # Same chart, but a different company domain → a different organization.
        impostor = make_user(db_session, email="jordan@impostor.test", org_domains=["impostor.test"], name="T")
        chart = [dict(m, email=m["email"].replace("jordan@lumen.test", "jordan@impostor.test")) for m in CHART]
        db_session.add(UserOrgChart(userId=impostor.id, sourceFormat="json", members=chart, memberCount=len(chart)))
        db_session.flush()
        people.sync_people(db_session, impostor)
        assert client.get("/api/architecture/manager", headers=auth_headers(impostor)).json() == []


class TestReadModelUnits:
    def test_parse_due(self):
        from app.services.architecture.read_model import _parse_due

        assert _parse_due("2026-10-15") == datetime(2026, 10, 15, 23, 59, tzinfo=timezone.utc)
        assert _parse_due("2026-10-15T09:30:00") == datetime(2026, 10, 15, 9, 30, tzinfo=timezone.utc)
        assert _parse_due("garbage") is None and _parse_due(None) is None

    def test_old_closed_work_not_loaded(self, client, db_session):
        from app.models import CommitmentStatus
        from app.services.architecture.read_model import ReadModel

        user = _user_with_chart(db_session, "jenna@lumen.test", "Jenna")
        old = NOW - timedelta(days=200)
        closed = make_commitment(db_session, user, createdAt=old, status=CommitmentStatus.completed, completedAt=old)
        open_old = make_commitment(db_session, user, createdAt=old)
        project_user(db_session, user)
        ids = {f.id for f in ReadModel(db_session, user).facts}
        assert str(open_old.id) in ids and str(closed.id) not in ids
