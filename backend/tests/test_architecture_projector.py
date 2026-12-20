"""Project Architecture P4: shadow projector over live commitments."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.models import (
    Account,
    ArchitectureHistory,
    Commitment,
    CommitmentStatus,
    CounterpartyKind,
    Initiative,
    OutputClass,
    PersonEntity,
)
from app.services.architecture import derived, history
from app.services.architecture.projector import project_user
from tests.factories import make_commitment, make_context, make_user

T0 = datetime(2026, 10, 5, 9, tzinfo=timezone.utc)


def _user(db):
    return make_user(db, email="jenna@lumen.test", org_domains=["lumen.test"], name="Jenna")


def _events(db, c):
    return [r[0] for r in history.event_rows(db, "commitment", c.id)]


def _person_email(db, person_id):
    return db.get(PersonEntity, person_id).canonicalEmail if person_id else None


class TestUserCommitment:
    def test_quote_ask_from_customer(self, db_session):
        user = _user(db_session)
        account = Account(userId=user.id, name="Fram Lab")
        db_session.add(account)
        db_session.flush()
        ctx = make_context(db_session, user, name="Fram Lab – TT Ultra second setup", accountId=account.id)
        c = make_commitment(
            db_session, user, context=ctx, counterpartyEmailOrDomain="meier@fram-lab.de",
            counterpartyName="Dr. Meier", counterpartyKind=CounterpartyKind.external,
            sourceSender="Dr. Meier <Meier@fram-lab.de>", sourceThreadId="t1", dealId="hs-42",
            createdAt=T0, acceptedAt=T0 + timedelta(minutes=30), updatedAt=T0,
        )

        assert project_user(db_session, user)["projected"] == 1
        db_session.expire_all()

        assert _person_email(db_session, c.holderPersonId) == "jenna@lumen.test"
        assert _person_email(db_session, c.owedToPersonId) == "meier@fram-lab.de"
        assert _person_email(db_session, c.requestedByPersonId) == "meier@fram-lab.de"
        assert c.requestedBySelf is False
        assert c.updatedAt == T0  # live row's updatedAt untouched
        assert c.primaryContextId == ctx.id  # live context untouched

        initiative = c.initiative
        assert (initiative.name, initiative.initiativeType, initiative.contextId) == (ctx.name, "relationship", ctx.id)
        assert (initiative.relCompany, initiative.relContact, initiative.crmDealId) == ("Fram Lab", "Dr. Meier", "hs-42")
        assert _person_email(db_session, initiative.ownerPersonId) == "jenna@lumen.test"
        assert initiative.ownerConfirmedAt is None  # proposed owner
        assert db_session.get(PersonEntity, c.owedToPersonId).isInternal is False
        assert _events(db_session, c) == ["created", "accepted"]

    def test_unprompted_promise_is_self_requested_and_acknowledged(self, db_session):
        user = _user(db_session)
        c = make_commitment(
            db_session, user, counterpartyEmailOrDomain="lead@mpg.de",
            sourceSender="Jenna <jenna@lumen.test>", createdAt=T0,
        )
        project_user(db_session, user)
        db_session.expire_all()
        assert c.requestedBySelf is True and c.requestedByPersonId is None
        assert _events(db_session, c) == ["created", "acknowledged"]

    def test_sentinel_and_domain_only_counterparties(self, db_session):
        user = _user(db_session)
        internal = make_commitment(db_session, user, counterpartyEmailOrDomain="__internal__",
                                   counterpartyKind=CounterpartyKind.sentinel)
        org_only = make_commitment(db_session, user, counterpartyEmailOrDomain="leadgrid.example")
        project_user(db_session, user)
        db_session.expire_all()
        assert (internal.owedToPersonId, internal.owedToOrg) == (None, None)
        assert (org_only.owedToPersonId, org_only.owedToOrg) == (None, "leadgrid.example")


class TestWaitingOn:
    def test_user_asks_colleague(self, db_session):
        user = _user(db_session)
        c = make_commitment(
            db_session, user, output_class=OutputClass.counterparty_commitment,
            counterpartyEmailOrDomain="planner@lumen.test", counterpartyKind=CounterpartyKind.internal,
            sourceSender="jenna@lumen.test",
        )
        project_user(db_session, user)
        db_session.expire_all()
        assert _person_email(db_session, c.holderPersonId) == "planner@lumen.test"
        assert _person_email(db_session, c.owedToPersonId) == "jenna@lumen.test"
        assert _person_email(db_session, c.requestedByPersonId) == "jenna@lumen.test"
        assert db_session.get(PersonEntity, c.holderPersonId).isInternal is True


class TestInitiativeResolution:
    def test_context_reused_thread_sibling_attached_unknown_left_empty(self, db_session):
        user = _user(db_session)
        ctx = make_context(db_session, user, name="OptiSupply")
        first = make_commitment(db_session, user, context=ctx, sourceThreadId="t9", createdAt=T0)
        second = make_commitment(db_session, user, context=ctx, createdAt=T0 + timedelta(hours=1))
        sibling = make_commitment(db_session, user, sourceThreadId="t9", createdAt=T0 + timedelta(hours=2))
        loose = make_commitment(db_session, user, sourceThreadId="t-other", createdAt=T0 + timedelta(hours=3))
        project_user(db_session, user)
        db_session.expire_all()
        assert first.initiativeId == second.initiativeId == sibling.initiativeId is not None
        assert loose.initiativeId is None  # not yet resolved: valid, a wrong merge is not
        assert db_session.query(Initiative).filter_by(userId=user.id).count() == 1


class TestIdempotencyAndLifecycle:
    def test_second_pass_adds_only_new_events(self, db_session):
        user = _user(db_session)
        due = datetime(2026, 10, 8, 23, 59, tzinfo=timezone.utc)
        c = make_commitment(db_session, user, createdAt=T0, deadlines={"explicit_deadline": due.isoformat()})
        assert project_user(db_session, user) == {"projected": 1, "accepted": 0, "done": 0, "linked": 0}
        assert project_user(db_session, user) == {"projected": 0, "accepted": 0, "done": 0, "linked": 0}

        db_session.query(Commitment).filter_by(id=c.id).update({
            "acceptedAt": T0 + timedelta(hours=1),
            "status": CommitmentStatus.completed,
            "completedAt": T0 + timedelta(days=2),
        })
        assert project_user(db_session, user) == {"projected": 0, "accepted": 1, "done": 1, "linked": 0}
        assert project_user(db_session, user) == {"projected": 0, "accepted": 0, "done": 0, "linked": 0}

        facts = derived.facts_from_history(str(c.id), "me", T0, due, history.event_rows(db_session, "commitment", c.id))
        assert derived.status(facts, T0 + timedelta(days=5)) == derived.ON_TIME

    def test_failing_row_is_skipped_not_fatal(self, db_session):
        from app.services.architecture import projector

        user = _user(db_session)
        bad = make_commitment(db_session, user, createdAt=T0)
        good = make_commitment(db_session, user, createdAt=T0 + timedelta(hours=1))
        real = projector._Projection.parties

        def parties(self, c):
            if c.id == bad.id:
                raise RuntimeError("poison")
            return real(self, c)

        with patch.object(projector._Projection, "parties", parties):
            assert project_user(db_session, user)["projected"] == 1
        assert _events(db_session, good) == ["created"]
        assert _events(db_session, bad) == []  # retried next run, never blocks the rest

    def test_nothing_to_do_writes_nothing(self, db_session):
        user = _user(db_session)
        assert project_user(db_session, user) == {"projected": 0, "accepted": 0, "done": 0, "linked": 0}
        assert db_session.query(ArchitectureHistory).filter_by(userId=user.id).count() == 0
