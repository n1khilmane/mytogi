"""Project Architecture P5: header capture + shadow To/CC, fan-out and waiting-on rules."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import text

from app.models import ArchitectureHistory, ArchitectureMessage, CommitmentStatus, OutputClass
from app.services.architecture import capture, history
from app.services.architecture.projector import project_user
from tests.factories import make_commitment, make_context, make_user

T0 = datetime(2026, 10, 5, 9, tzinfo=timezone.utc)


def _headers(frm, to, cc=None):
    h = [{"name": "From", "value": frm}, {"name": "To", "value": to}]
    if cc:
        h.append({"name": "cc", "value": cc})
    return h


def _user(db):
    return make_user(db, email="jenna@lumen.test", org_domains=["lumen.test"], name="Jenna")


def _created_payload(db, c):
    return db.query(ArchitectureHistory.payload).filter_by(
        entityId=c.id, kind="event", eventName="created").one()[0]


def _capture(db, user, message_id, headers, direction):
    with patch.object(capture.settings, "ARCHITECTURE_SHADOW_ENABLED", True):
        capture.capture_message(db, user_id=user.id, message_id=message_id, thread_id="t1",
                                headers=headers, direction=direction, internal_date_ms="1791190800000")


class TestCapture:
    def test_flag_off_writes_nothing(self, db_session):
        user = _user(db_session)
        with patch.object(capture.settings, "ARCHITECTURE_SHADOW_ENABLED", False):
            capture.capture_message(db_session, user_id=user.id, message_id="m1", thread_id=None,
                                    headers=_headers("a@x.de", "b@y.de"), direction="inbound")
        assert db_session.query(ArchitectureMessage).count() == 0

    def test_parses_and_is_idempotent(self, db_session):
        user = _user(db_session)
        headers = _headers("Dr. Meier <Meier@fram-lab.de>", "Jenna <jenna@lumen.test>, irina@lumen.test",
                           "Jordan <jordan@lumen.test>")
        _capture(db_session, user, "m1", headers, "inbound")
        _capture(db_session, user, "m1", headers, "inbound")
        row = db_session.query(ArchitectureMessage).one()
        assert row.fromEmail == "meier@fram-lab.de"
        assert row.toEmails == ["jenna@lumen.test", "irina@lumen.test"]
        assert row.ccEmails == ["jordan@lumen.test"]
        assert row.sentAt is not None

    def test_failure_never_poisons_the_live_transaction(self, db_session):
        user = _user(db_session)
        bad_user_id = "00000000-0000-0000-0000-000000000000"  # FK violation inside the savepoint
        with patch.object(capture.settings, "ARCHITECTURE_SHADOW_ENABLED", True):
            capture.capture_message(db_session, user_id=bad_user_id, message_id="m1", thread_id=None,
                                    headers=_headers("a@x.de", "b@y.de"), direction="inbound")
        assert db_session.execute(text("select 1")).scalar() == 1  # transaction still usable
        make_commitment(db_session, user)  # live writes still work


class TestToVsCc:
    def test_cc_only_flagged(self, db_session):
        user = _user(db_session)
        _capture(db_session, user, "m-cc", _headers("colin@lumen.test", "abhinav@lumen.test",
                                                    "jenna@lumen.test"), "inbound")
        _capture(db_session, user, "m-to", _headers("colin@lumen.test", "jenna@lumen.test"), "inbound")
        cc = make_commitment(db_session, user, sourceId="m-cc")
        to = make_commitment(db_session, user, sourceId="m-to")
        project_user(db_session, user)
        assert _created_payload(db_session, cc).get("ccOnly") is True
        assert "ccOnly" not in _created_payload(db_session, to)

    def test_fan_out_addressees(self, db_session):
        user = _user(db_session)
        _capture(db_session, user, "m-fan", _headers(
            "jenna@lumen.test", "irina@lumen.test, abhinav@lumen.test", "jordan@lumen.test"), "sent")
        woo = make_commitment(db_session, user, sourceId="m-fan", output_class=OutputClass.counterparty_commitment,
                              counterpartyEmailOrDomain="irina@lumen.test", sourceSender="jenna@lumen.test")
        project_user(db_session, user)
        assert _created_payload(db_session, woo)["fanOut"] == ["irina@lumen.test", "abhinav@lumen.test"]


class TestWaitingOnProposal:
    def _quote_and_ask(self, db, user, ctx, **woo_overrides):
        quote = make_commitment(db, user, context=ctx, counterpartyEmailOrDomain="meier@fram-lab.de", createdAt=T0)
        ask = make_commitment(db, user, context=ctx, output_class=OutputClass.counterparty_commitment,
                              counterpartyEmailOrDomain="planner@lumen.test", sourceSender="jenna@lumen.test",
                              createdAt=T0 + timedelta(hours=2), **woo_overrides)
        return quote, ask

    def test_single_candidate_linked_then_unblocked_on_close(self, db_session):
        user = _user(db_session)
        ctx = make_context(db_session, user, name="Fram Lab")
        quote, ask = self._quote_and_ask(db_session, user, ctx)
        assert project_user(db_session, user)["linked"] == 1
        db_session.expire_all()
        assert quote.waitingOnCommitmentId == ask.id
        assert [r[0] for r in history.event_rows(db_session, "commitment", quote.id)] == ["created", "blocked"]

        db_session.execute(text('update commitments set status = :s, "completedAt" = :at where id = :id'),
                           {"s": CommitmentStatus.completed.name, "at": T0 + timedelta(days=1), "id": ask.id})
        project_user(db_session, user)
        db_session.expire_all()
        assert quote.waitingOnCommitmentId is None
        assert [r[0] for r in history.event_rows(db_session, "commitment", quote.id)] == ["created", "blocked", "unblocked"]

    def test_ambiguous_proposes_nothing(self, db_session):
        user = _user(db_session)
        ctx = make_context(db_session, user, name="Fram Lab")
        make_commitment(db_session, user, context=ctx, createdAt=T0 - timedelta(hours=1))
        quote, _ = self._quote_and_ask(db_session, user, ctx)
        assert project_user(db_session, user)["linked"] == 0
        db_session.expire_all()
        assert quote.waitingOnCommitmentId is None


class TestFanOutUnblock:
    def _complete(self, db, c, at):
        db.execute(text('update commitments set status = :s, "completedAt" = :at where id = :id'),
                   {"s": CommitmentStatus.completed.name, "at": at, "id": c.id})

    def test_held_commitment_stays_blocked_until_the_last_addressee_closes(self, db_session):
        """Worked example 4: the review pack leaves My commitments while ANY of the
        addressees is open, and returns only when the last one closes."""
        user = _user(db_session)
        ctx = make_context(db_session, user, name="Weekly pipeline review")
        pack = make_commitment(db_session, user, context=ctx, createdAt=T0)
        _capture(db_session, user, "m-fan", _headers("jenna@lumen.test", "irina@lumen.test, abhinav@lumen.test"), "sent")
        kids = [
            make_commitment(db_session, user, context=ctx, sourceId="m-fan", output_class=OutputClass.counterparty_commitment,
                            counterpartyEmailOrDomain=f"{tse}@lumen.test", sourceSender="jenna@lumen.test",
                            createdAt=T0 + timedelta(hours=1))
            for tse in ("irina", "abhinav")
        ]
        assert project_user(db_session, user)["linked"] == 1
        db_session.expire_all()
        assert pack.waitingOnCommitmentId in {k.id for k in kids}

        self._complete(db_session, kids[0], T0 + timedelta(days=1))
        assert project_user(db_session, user)["done"] == 1
        db_session.expire_all()
        assert pack.waitingOnCommitmentId is not None  # 1 of 2: still blocked
        assert [r[0] for r in history.event_rows(db_session, "commitment", pack.id)] == ["created", "blocked"]

        self._complete(db_session, kids[1], T0 + timedelta(days=2))
        assert project_user(db_session, user)["done"] == 1
        db_session.expire_all()
        assert pack.waitingOnCommitmentId is None  # 2 of 2: unblocked, whichever child it pointed at
        assert [r[0] for r in history.event_rows(db_session, "commitment", pack.id)] == ["created", "blocked", "unblocked"]


class TestLiveHookWiring:
    def test_scan_calls_capture_at_both_sites(self):
        import inspect

        from app.services.gmail import gmail

        source = inspect.getsource(gmail)
        assert source.count("capture_message(") == 2
