"""Derived (introspective) fields against the six verified worked examples in
"Togi Commitment Architecture - Handoff Spec" (7 Oct 2026). Each test replays one
example and asserts the views, initiative status and delivery status the spec
states at each point in time. Pure — no DB, except TestHistoryToStatus.
"""
from datetime import datetime, timedelta, timezone

from app.services.architecture import derived as d
from app.services.architecture import history
from app.services.architecture.derived import (
    BlockInterval,
    CommitmentFacts,
    DueChange,
    PersonInfo,
)
from tests.factories import make_commitment


def t(month, day, hour=12, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=timezone.utc)


def eod(month, day):
    return t(month, day, 23, 59)


PEOPLE = {
    "jordan": PersonInfo("Jordan", team="Management", is_internal=True),
    "steffen": PersonInfo("Steffen", team="Finance", is_internal=True),
    "jenna": PersonInfo("Jenna", team="Sales", is_internal=True),
    "irina": PersonInfo("Irina", team="Sales", is_internal=True),
    "abhinav": PersonInfo("Abhinav", team="Sales", is_internal=True),
    "marco": PersonInfo("Marco", team="Sales", is_internal=True),
    "colin": PersonInfo("Colin", team="Sales Ops", is_internal=True),
    "planner": PersonInfo("Production planner", team="Production", is_internal=True),
    "demo_mgr": PersonInfo("Demo-unit manager", team="Production", is_internal=True),
    "optisupply_pm": PersonInfo("OptiSupply purchasing", is_internal=False),
    "meier": PersonInfo("Dr. Meier", is_internal=False),
    "leadgrid_am": PersonInfo("Leadgrid AM", is_internal=False),
    "mpg_lead": PersonInfo("Max Planck group lead", is_internal=False),
}


class TestWorkedExample1OptiSupplyTerms:
    """Partner asks Jordan to confirm 2027 terms; Jordan waits on Steffen (Finance)."""

    def setup_method(self):
        self.confirm = CommitmentFacts(
            id="confirm", holder="jordan", created_at=t(10, 1), due=eod(10, 15), mode="Decide",
            accepted_at=t(10, 1, 13), blocked=[BlockInterval(t(10, 2), t(10, 9))],
            waiting_on="thresholds", done_at=t(10, 12),
        )
        self.thresholds = CommitmentFacts(
            id="thresholds", holder="steffen", created_at=t(10, 2), due=eod(10, 10),
            accepted_at=t(10, 2), done_at=t(10, 9),
        )
        self.all = [self.confirm, self.thresholds]

    def test_at_arrival_waiting_on_me(self):
        now = t(10, 1, 14)
        assert [c.id for c in d.my_commitments(self.all, "jordan", now)] == ["confirm"]
        assert d.waiting_on_others(self.all, "jordan", now) == []
        assert d.initiative_status(self.all, "jordan", PEOPLE, now).render(PEOPLE) == "waiting on me"

    def test_during_wait_blocked_commitment_leaves_my_commitments(self):
        now = t(10, 5)
        assert d.my_commitments(self.all, "jordan", now) == []
        [item] = d.waiting_on_others(self.all, "jordan", now)
        assert (item.waiting_on.id, item.unlocks.id) == ("thresholds", "confirm")
        status = d.initiative_status(self.all, "jordan", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on another team (Steffen), then me"

    def test_steffen_replies_block_clears(self):
        now = t(10, 10)
        assert [c.id for c in d.my_commitments(self.all, "jordan", now)] == ["confirm"]
        assert d.initiative_status(self.all, "jordan", PEOPLE, now).value == d.ME

    def test_close(self):
        now = t(10, 13)
        assert d.status(self.confirm, now) == d.ON_TIME
        assert d.status(self.thresholds, now) == d.ON_TIME
        assert d.cycle_time(self.confirm, now) == timedelta(days=11)
        assert d.initiative_status(self.all, "jordan", PEOPLE, now).value == d.NOTHING_OPEN


class TestWorkedExample2FramLabQuote:
    """Requester's order timing is the Due; holder tightens it; lead-time dependency."""

    def setup_method(self):
        self.quote = CommitmentFacts(
            id="quote", holder="jenna", created_at=t(10, 5, 9), due=eod(10, 31),
            accepted_at=t(10, 5, 9, 30), acknowledged_at=t(10, 5, 11),
            due_changes=[DueChange(t(10, 5, 11), eod(10, 8), d.DUE_TIGHTEN)],
            blocked=[BlockInterval(t(10, 5, 14), t(10, 7, 15))], waiting_on="leadtime",
            done_at=t(10, 8, 16),
        )
        self.leadtime = CommitmentFacts(
            id="leadtime", holder="planner", created_at=t(10, 5, 14), due=eod(10, 7),
            done_at=t(10, 7, 15),
        )
        self.all = [self.quote, self.leadtime]

    def test_holder_tightens_due(self):
        assert d.effective_due(self.quote, t(10, 5, 10)) == eod(10, 31)
        assert d.effective_due(self.quote, t(10, 5, 12)) == eod(10, 8)
        assert d.response_time(self.quote, t(10, 6)) == timedelta(hours=2)

    def test_during_wait(self):
        now = t(10, 6)
        assert d.my_commitments(self.all, "jenna", now) == []
        status = d.initiative_status(self.all, "jenna", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on another team (Production planner), then me"

    def test_delivered_on_time_against_tightened_due(self):
        assert d.status(self.quote, t(10, 9)) == d.ON_TIME


class TestWorkedExample3DiscountApproval:
    """Decide on a deal Jordan doesn't own; reply creates a new self-requested commitment."""

    def setup_method(self):
        self.price = CommitmentFacts(
            id="A", holder="jenna", created_at=t(10, 12, 9), due=eod(10, 16), initiative="deal",
            accepted_at=t(10, 12, 9), blocked=[BlockInterval(t(10, 12, 10), t(10, 14, 10))],
            waiting_on="B", done_at=t(10, 15, 10),
        )
        self.approve = CommitmentFacts(
            id="B", holder="jordan", created_at=t(10, 12, 10), due=eod(10, 15), initiative="deal",
            mode="Decide", accepted_at=t(10, 12, 11), done_at=t(10, 14, 10),
        )
        self.writeup = CommitmentFacts(
            id="C", holder="jordan", created_at=t(10, 14, 10), due=eod(10, 19),
            initiative="authority", mode="Build", accepted_at=t(10, 14, 10), done_at=t(10, 19, 9),
        )
        self.deal = [self.price, self.approve]
        self.all = self.deal + [self.writeup]

    def test_views_while_thomas_decides(self):
        now = t(10, 13)
        assert [c.id for c in d.my_commitments(self.all, "jordan", now)] == ["B"]
        [(decide, behind)] = d.decide_queue(self.all, "jordan", now)
        assert decide.id == "B" and [c.id for c in behind] == ["A"]
        assert d.my_commitments(self.all, "jenna", now) == []
        status = d.initiative_status(self.deal, "jenna", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on another team (Jordan), then me"

    def test_after_approval(self):
        now = t(10, 14, 12)
        assert [c.id for c in d.my_commitments(self.all, "jenna", now)] == ["A"]
        assert d.initiative_status(self.deal, "jenna", PEOPLE, now).value == d.ME
        assert d.initiative_status([self.writeup], "jordan", PEOPLE, now).value == d.ME

    def test_all_on_time(self):
        now = t(10, 20)
        assert {c.id: d.status(c, now) for c in self.all} == {"A": d.ON_TIME, "B": d.ON_TIME, "C": d.ON_TIME}


class TestWorkedExample4WeeklyFanOut:
    """Colin's ask to four TSEs: fan-out parent, per-person progress, recurrence misses."""

    def setup_method(self):
        due = t(10, 14, 18)
        done = {"jenna": t(10, 14, 14, 30), "irina": t(10, 14, 16), "abhinav": t(10, 15, 8), "marco": t(10, 15, 8)}
        self.parent = CommitmentFacts(
            id="F", holder="colin", created_at=t(10, 14, 9), is_fanout_parent=True, done_at=t(10, 15, 8),
        )
        self.children = [
            CommitmentFacts(id=f"u-{p}", holder=p, created_at=t(10, 14, 9), due=due, parent="F",
                            accepted_at=t(10, 14, 9, 30), done_at=done[p])
            for p in ("jenna", "irina", "abhinav", "marco")
        ]
        self.pack = CommitmentFacts(
            id="pack", holder="colin", created_at=t(10, 13), due=t(10, 15, 9), waiting_on="F",
            blocked=[BlockInterval(t(10, 14, 9), t(10, 15, 8))], done_at=t(10, 15, 8, 50),
        )
        self.all = [self.parent, self.pack] + self.children

    def test_at_arrival(self):
        now = t(10, 14, 10)
        assert d.my_commitments(self.all, "colin", now) == []
        [item] = d.waiting_on_others(self.all, "colin", now)
        assert (item.waiting_on.id, item.unlocks.id, item.done, item.total) == ("F", "pack", 0, 4)
        status = d.initiative_status(self.all, "colin", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on my team (Jenna, Irina, Abhinav, Marco), then me"
        assert [c.id for c in d.my_commitments(self.all, "jenna", now)] == ["u-jenna"]

    def test_after_6pm_two_slipped(self):
        now = t(10, 14, 19)
        [item] = d.waiting_on_others(self.all, "colin", now)
        assert (item.done, item.outstanding) == (2, ["abhinav", "marco"])
        assert d.status(self.children[2], now) == d.SLIPPED
        status = d.initiative_status(self.all, "colin", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on my team (Abhinav, Marco), then me"

    def test_thursday_close(self):
        now = t(10, 15, 9)
        statuses = [d.status(c, now) for c in self.children]
        assert statuses == [d.ON_TIME, d.ON_TIME, d.LATE, d.LATE]
        assert d.status(self.pack, now) == d.ON_TIME
        assert d.recurrence_misses(self.children, now) == {"abhinav": 1, "marco": 1}
        assert d.counts_against_holder(self.children[3], now)


class TestWorkedExample5LeadgridRenewal:
    """Slip by silence; late vs late-blocked; nudge; status built from History rows."""

    def setup_method(self):
        self.reply = d.facts_from_history(
            "A", "colin", t(10, 1), eod(10, 15),
            [
                ("accepted", t(10, 1, 13), None),
                ("blocked", t(10, 3), {"waitingOn": "B"}),
                ("unblocked", t(10, 17, 10), None),
                ("done", t(10, 17, 15), None),
            ],
            mode="Decide",
        )
        self.decision = d.facts_from_history(
            "B", "jordan", t(10, 3), eod(10, 15),
            [("accepted", t(10, 3, 12), None), ("nudge", t(10, 10), None), ("done", t(10, 17, 10), None)],
            mode="Decide",
        )
        self.all = [self.reply, self.decision]

    def test_history_adapter(self):
        assert self.reply.waiting_on == "B"
        assert self.reply.blocked == [BlockInterval(t(10, 3), t(10, 17, 10))]

    def test_october_16_both_slipped(self):
        now = t(10, 16)
        assert d.status(self.reply, now) == d.SLIPPED
        assert d.status(self.decision, now) == d.SLIPPED
        [(decide, behind)] = d.decide_queue(self.all, "jordan", now)
        assert [c.id for c in behind] == ["A"]
        status = d.initiative_status(self.all, "colin", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on another team (Jordan), then me"

    def test_late_vs_late_blocked(self):
        now = t(10, 18)
        assert d.status(self.decision, now) == d.LATE
        assert d.nudge_count(self.decision, now) == 1
        assert d.counts_against_holder(self.decision, now)
        assert d.status(self.reply, now) == d.LATE_BLOCKED
        assert not d.counts_against_holder(self.reply, now)


class TestWorkedExample6VolunteeredDeliverables:
    """Unprompted promise splits in two; inferred due from purpose clause; customer nudge."""

    def setup_method(self):
        self.note = CommitmentFacts(
            id="A", holder="irina", created_at=t(10, 5, 17), due=eod(10, 6),
            accepted_at=t(10, 5, 17), acknowledged_at=t(10, 5, 17), done_at=t(10, 6, 10),
        )
        self.schedule = CommitmentFacts(
            id="B", holder="irina", created_at=t(10, 5, 17), due=eod(10, 9),
            accepted_at=t(10, 5, 17), acknowledged_at=t(10, 5, 17),
            blocked=[BlockInterval(t(10, 6, 11), t(10, 8, 15))], waiting_on="C",
            nudges=[t(10, 8, 9)], done_at=t(10, 9, 11),
        )
        self.loaner = CommitmentFacts(
            id="C", holder="demo_mgr", created_at=t(10, 6, 11), due=eod(10, 8), done_at=t(10, 8, 15),
        )
        self.all = [self.note, self.schedule, self.loaner]

    def test_acknowledged_at_creation(self):
        assert d.response_time(self.note, t(10, 6)) == timedelta(0)

    def test_during_wait(self):
        now = t(10, 7)
        assert d.my_commitments(self.all, "irina", now) == []
        status = d.initiative_status(self.all, "irina", PEOPLE, now)
        assert status.render(PEOPLE) == "waiting on another team (Demo-unit manager), then me"

    def test_all_delivered_on_time(self):
        now = t(10, 10)
        assert [d.status(c, now) for c in self.all] == [d.ON_TIME] * 3
        assert d.nudge_count(self.schedule, now) == 1


class TestEdgeRules:
    def test_withdrawn_beats_slip_and_never_counts(self):
        c = CommitmentFacts(id="x", holder="jenna", created_at=t(10, 1), due=eod(10, 2),
                            accepted_at=t(10, 1), withdrawn_at=t(10, 5))
        assert d.status(c, t(10, 4)) == d.SLIPPED
        assert d.status(c, t(10, 6)) == d.WITHDRAWN
        assert not d.counts_against_holder(c, t(10, 6))

    def test_unaccepted_never_counts(self):
        c = CommitmentFacts(id="x", holder="jenna", created_at=t(10, 1), due=eod(10, 2), done_at=t(10, 5))
        assert d.status(c, t(10, 6)) == d.LATE
        assert not d.counts_against_holder(c, t(10, 6))

    def test_proposed_move_only_counts_once_agreed(self):
        c = CommitmentFacts(id="x", holder="jenna", created_at=t(10, 1), due=eod(10, 2),
                            due_changes=[DueChange(t(10, 1, 14), eod(10, 6), d.DUE_PROPOSED_MOVE)],
                            done_at=t(10, 5))
        assert d.status(c, t(10, 6)) == d.LATE
        c.due_changes.append(DueChange(t(10, 2, 9), eod(10, 6), d.DUE_AGREED_MOVE))
        assert d.status(c, t(10, 6)) == d.ON_TIME

    def test_external_holder_is_counterparty_and_unclaimed_group_ask(self):
        ext = CommitmentFacts(id="x", holder="meier", created_at=t(10, 1), due=eod(10, 3))
        assert d.initiative_status([ext], "jenna", PEOPLE, t(10, 2)).value == d.COUNTERPARTY
        group = CommitmentFacts(id="y", holder=None, created_at=t(10, 1), due=eod(10, 3))
        assert d.initiative_status([group], "jenna", PEOPLE, t(10, 2)).value == d.UNCLAIMED

    def test_malformed_due_change_is_skipped(self):
        f = d.facts_from_history("x", "jenna", t(10, 1), eod(10, 5), [
            ("due_changed", t(10, 2), {"kind": d.DUE_TIGHTEN}),
            ("due_changed", t(10, 2), {"newDue": "nope", "kind": d.DUE_TIGHTEN}),
            ("due_changed", t(10, 2), {"newDue": "2026-10-04T12:00:00", "kind": "bogus"}),
            ("due_changed", t(10, 3), {"newDue": "2026-10-04T12:00:00", "kind": d.DUE_TIGHTEN}),
        ])
        assert f.due_changes == [DueChange(t(10, 3), t(10, 4), d.DUE_TIGHTEN)]  # naive → UTC
        assert d.status(f, t(10, 5)) == d.SLIPPED

    def test_future_facts_ignored(self):
        c = CommitmentFacts(id="x", holder="jenna", created_at=t(10, 5))
        assert d.my_commitments([c], "jenna", t(10, 4)) == []


class TestHistoryToStatus:
    def test_events_feed_derived_status(self, db_session, test_user):
        """History → facts → status: the status is arithmetic on History, never stored."""
        c = make_commitment(db_session, test_user)
        created = datetime(2026, 10, 1, 9, tzinfo=timezone.utc)
        due = datetime(2026, 10, 15, 23, 59, tzinfo=timezone.utc)
        for event, day in (("created", 1), ("accepted", 1), ("done", 17)):
            history.record_event(
                db_session, user_id=test_user.id, entity_type="commitment", entity_id=c.id,
                event=event, actor_type="togi", occurred_at=datetime(2026, 10, day, 10, tzinfo=timezone.utc),
            )
        db_session.flush()
        facts = d.facts_from_history(str(c.id), "colin", created, due, history.event_rows(db_session, "commitment", c.id))
        now = datetime(2026, 10, 20, tzinfo=timezone.utc)
        assert d.status(facts, now) == d.LATE
        assert d.counts_against_holder(facts, now)
