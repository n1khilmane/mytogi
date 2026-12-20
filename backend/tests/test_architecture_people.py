"""Project Architecture P3: organizations, internal/external, Person seeding."""
from unittest.mock import patch

from app.models import ArchitectureHistory, Organization, PersonEntity, UserOrgChart, UserResponsibilityProfile
from app.services.architecture import history, people
from app.services.architecture.taxonomy import OTHER
from tests.factories import make_user

CHART = [
    {"name": "Jordan", "email": "Jordan@lumen.test", "title": "CEO", "managerEmail": None, "dept": "Management"},
    {"name": "Colin", "email": "colin@lumen.test", "title": "Sales Operations Manager", "managerEmail": "jordan@lumen.test", "dept": None},
    {"name": "Jenna", "email": "jenna@lumen.test", "title": "Technical Sales Engineer", "managerEmail": "jordan@lumen.test", "dept": "Sales"},
    {"name": "Steffen", "email": "steffen@lumen.test", "title": "Director", "managerEmail": "jordan@lumen.test", "dept": "Finance"},
]


def _person(db, user, email):
    return db.query(PersonEntity).filter_by(userId=user.id, canonicalEmail=email).one()


class TestNormalizeTeam:
    def test_mapping(self):
        assert people.normalize_team("Sales") == "Sales"
        assert people.normalize_team(None, "Sales Operations Manager") == "Sales Ops"
        assert people.normalize_team("Finance", "Director") == "Finance"
        assert people.normalize_team(None, "Director") == OTHER  # "cto" inside "director" must not match
        assert people.normalize_team(None, "Product Marketing Lead") == "Marketing"
        assert people.normalize_team(None, None) is None


class TestOrganization:
    def test_same_domain_users_share_org_personal_domains_do_not(self, db_session):
        a = make_user(db_session, email="jordan@lumen.test", org_domains=["lumen.test"])
        b = make_user(db_session, email="jenna@lumen.test")
        c = make_user(db_session, email="someone@gmail.com")
        d = make_user(db_session, email="other@gmail.com")
        org_a, org_b = people.resolve_organization(db_session, a), people.resolve_organization(db_session, b)
        assert org_a.id == org_b.id and org_a.domains == ["lumen.test"]
        assert people.resolve_organization(db_session, c).id != people.resolve_organization(db_session, d).id
        assert people.resolve_organization(db_session, a).id == org_a.id  # idempotent

    def test_is_internal(self):
        org = Organization(name="x", domains=["lumen.test", "lumen-sub.test"], internalEmails=["partner@gmail.com"])
        assert people.is_internal("a@LUMEN-SUB.test", org) is True
        assert people.is_internal("Partner@gmail.com", org) is True
        assert people.is_internal("meier@fram-lab.de", org) is False
        assert people.is_internal("meier@fram-lab.de", org, PersonEntity(isInternal=True)) is True
        assert people.is_internal("", org) is None


class TestSyncPeople:
    def _setup(self, db):
        user = make_user(db, email="jordan@lumen.test", org_domains=["lumen.test"], name="Jordan")
        db.add(UserOrgChart(userId=user.id, sourceFormat="json", members=CHART, memberCount=len(CHART)))
        db.add(UserResponsibilityProfile(userId=user.id, roleDescription="CEO", coreAreas=["Partner relationships", "Pricing"]))
        db.flush()
        return user

    def test_seeds_persons_from_org_chart_and_profile(self, db_session):
        user = self._setup(db_session)
        result = people.sync_people(db_session, user)
        assert result["orgChartPersons"] == 4
        jordan, colin = _person(db_session, user, "jordan@lumen.test"), _person(db_session, user, "colin@lumen.test")
        steffen = _person(db_session, user, "steffen@lumen.test")
        assert jordan.responsibilities == "CEO\n- Partner relationships\n- Pricing"
        assert jordan.responsibilitiesSource == "profile" and jordan.team == "Management"
        assert jordan.roleTitle == "CEO"  # from the org chart title, not the profile's free text
        assert (colin.team, colin.isInternal, colin.reportsToPersonId) == ("Sales Ops", True, jordan.id)
        assert steffen.team == "Finance"
        assert colin.identities is None  # live completion gate reads identities; never set

    def test_idempotent_and_respects_person_corrections(self, db_session):
        user = self._setup(db_session)
        people.sync_people(db_session, user)
        colin = _person(db_session, user, "colin@lumen.test")
        history.record_change(db_session, user_id=user.id, entity_type="person", entity_id=colin.id,
                              field="team", old=colin.team, new="Sales", actor_type="person", actor_ref="jordan")
        colin.team = "Sales"
        db_session.flush()
        before = db_session.query(ArchitectureHistory).count()
        people.sync_people(db_session, user)
        assert colin.team == "Sales"  # the correction wins over the org chart
        assert db_session.query(ArchitectureHistory).count() == before  # nothing changed, nothing written


class TestShadowJob:
    def test_flag_off_does_nothing(self):
        from app.jobs import architecture

        with patch.object(architecture.settings, "ARCHITECTURE_SHADOW_ENABLED", False), \
                patch.object(architecture, "SessionLocal") as session:
            assert architecture.sync_people() == {"skipped": "flag_off"}
            session.assert_not_called()

    def test_overlapping_run_is_skipped(self):
        from app.jobs import architecture

        class Locked:
            def set(self, *_a, **_k):
                return False

        with patch.object(architecture.settings, "ARCHITECTURE_SHADOW_ENABLED", True), \
                patch.object(architecture.redis_lib, "from_url", return_value=Locked()), \
                patch.object(architecture, "SessionLocal") as session:
            assert architecture.sync_people() == {"skipped": "already_running"}
            session.assert_not_called()

    def test_routing_and_schedule_defaults(self):
        from app.jobs.celery_app import celery_app

        assert "app.jobs.architecture.*" not in (celery_app.conf.task_routes or {})  # live routing untouched
        arch = {k: v for k, v in celery_app.conf.beat_schedule.items() if k.startswith("architecture-")}
        # shadow on by default, classifier off by default
        assert set(arch) == {"architecture-sync-people", "architecture-project-commitments"}
        assert all(v["options"]["queue"] == "architecture" for v in arch.values())  # never the live worker's queue

    def test_one_user_failing_does_not_stop_others(self):
        from app.jobs import architecture

        calls = []

        def step(_db, user):
            calls.append(user)
            if user == "u1":
                raise RuntimeError("boom")

        class FakeDB:
            def query(self, *_):
                return self

            def all(self):
                return [("u1",), ("u2",)]

            def get(self, _model, user_id):
                return user_id

            def commit(self):
                pass

            def rollback(self):
                pass

            def close(self):
                pass

        with patch.object(architecture.settings, "ARCHITECTURE_SHADOW_ENABLED", True), \
                patch.object(architecture, "SessionLocal", FakeDB):
            result = architecture._run("test", step)
        assert calls == ["u1", "u2"] and (result["ok"], result["failed"]) == (1, 1)
