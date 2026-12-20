"""Analytics metrics (docs/specs/analytics/spec.md) against the test DB.

`now` is pinned to Wednesday 2026-11-11 15:00 UTC; with weeks=4 the range starts
Monday 2026-10-19 and the previous range starts Monday 2026-09-21.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.models import CommitmentStatus, FollowupDraft, FollowupDraftStatus, OutputClass, TaskStatus
from app.services.analytics.calendar_load import hours_by_day
from app.services.analytics.metrics import build_analytics, next_work_week, resolve_tz
from tests.factories import (
    auth_headers,
    make_commitment,
    make_email_processed,
    make_task,
    make_user,
)

NOW = datetime(2026, 11, 11, 15, 0, tzinfo=timezone.utc)
UTC = ZoneInfo("UTC")


def at(days_ago: float, hour: int = 12) -> datetime:
    d = NOW - timedelta(days=days_ago)
    return d.replace(hour=hour, minute=0, second=0, microsecond=0)


def run(db, user, weeks=4, tz=UTC, meeting_hours=None):
    return build_analytics(db, user, weeks=weeks, tz=tz, now=NOW, meeting_hours=meeting_hours)


def done_mine(db, user, *, due, done, **kw):
    t = make_task(db, user, status=TaskStatus.scheduled, dueDate=due, createdAt=kw.pop("createdAt", at(30)), **kw)
    t.status = TaskStatus.completed
    t.completedAt = done
    db.flush()
    return t


def done_woo(db, user, *, created, done, commitment=None, **kw):
    t = make_task(db, user, status=TaskStatus.pending, createdAt=created, commitment=commitment, **kw)
    t.status = TaskStatus.completed
    t.completedAt = done
    db.flush()
    return t


def test_done_on_time_uses_original_due_and_gates_on_five(db_session):
    user = make_user(db_session)
    for i in range(4):
        done_mine(db_session, user, due=at(5), done=at(6))  # early → on time
    r = run(db_session, user)
    assert r["doneOnTime"] == {"value": None, "n": 4, "onTime": 4, "previous": None, "delta": None}

    pushed = done_mine(db_session, user, due=at(10), done=at(3))
    pushed.dueDate = at(1)  # pushed later: still judged by the original date → late
    db_session.flush()
    r = run(db_session, user)
    assert r["doneOnTime"]["n"] == 5 and r["doneOnTime"]["onTime"] == 4
    assert r["doneOnTime"]["value"] == 80


def test_same_day_completion_counts_on_time_in_viewer_tz(db_session):
    user = make_user(db_session)
    berlin = ZoneInfo("Europe/Berlin")
    # Due 17:00 Berlin on Nov 9, finished 23:30 Berlin the same day (22:30 UTC).
    for _ in range(5):
        done_mine(db_session, user, due=datetime(2026, 11, 9, 16, 0, tzinfo=timezone.utc),
                  done=datetime(2026, 11, 9, 22, 30, tzinfo=timezone.utc))
    assert run(db_session, user, tz=berlin)["doneOnTime"]["value"] == 100


def test_undated_and_woo_tasks_are_excluded_from_on_time(db_session):
    user = make_user(db_session)
    done_mine(db_session, user, due=None, done=at(2))
    done_woo(db_session, user, created=at(9), done=at(2))
    assert run(db_session, user)["doneOnTime"]["n"] == 0


def test_weekly_bars_split_on_time_and_late(db_session):
    user = make_user(db_session)
    done_mine(db_session, user, due=at(1), done=at(2))   # this week, on time
    done_mine(db_session, user, due=at(7), done=at(8))   # week of 11/2, on time
    done_mine(db_session, user, due=at(12), done=at(8))  # week of 11/2, late
    bars = run(db_session, user)["weekly"]
    assert [b["label"] for b in bars] == ["10/19", "10/26", "11/2", "This wk"]
    assert bars[2] == {"weekStart": "2026-11-02", "label": "11/2", "onTime": 1, "late": 1}
    assert bars[3]["onTime"] == 1 and bars[3]["late"] == 0
    assert len(run(db_session, user, weeks=8)["weekly"]) == 8


def test_slipped_now_uses_current_due_and_skips_woo(db_session):
    user = make_user(db_session)
    make_task(db_session, user, status=TaskStatus.needs_attention, dueDate=at(4))
    make_task(db_session, user, status=TaskStatus.scheduled, dueDate=at(1))
    make_task(db_session, user, status=TaskStatus.scheduled, dueDate=at(0))   # due today: not late
    make_task(db_session, user, status=TaskStatus.pending, dueDate=at(9))     # waiting-on
    assert run(db_session, user)["slippedNow"] == {"value": 2, "oldestDaysLate": 4}


def test_waiting_on_others_average_and_slowest(db_session):
    user = make_user(db_session, waitingOnDefaultDueDays=5)
    steffen = make_commitment(db_session, user, output_class=OutputClass.counterparty_commitment,
                              counterpartyName="Steffen")
    legal = make_commitment(db_session, user, output_class=OutputClass.counterparty_commitment,
                            counterpartyName="Legal")
    for _ in range(3):
        done_woo(db_session, user, created=at(10), done=at(3), commitment=steffen)  # 7 d
    for _ in range(2):
        done_woo(db_session, user, created=at(5), done=at(3), commitment=legal)     # 2 d
    done_woo(db_session, user, created=at(4), done=at(3),
             flags={"blocker": {"text": "x", "personName": "Solo"}})                 # 1 item only
    r = run(db_session, user)
    assert r["waitingOnOthers"]["n"] == 6
    assert r["waitingOnOthers"]["value"] == round((7 * 3 + 2 * 2 + 1) / 6, 1)
    people = r["slowest"]["people"]
    assert [p["name"] for p in people] == ["Steffen", "Legal"]
    assert people[0]["overWindow"] is True and people[1]["overWindow"] is False
    assert r["slowest"]["windowDays"] == 5


def test_domains_share_by_area(db_session):
    user = make_user(db_session)
    for _ in range(3):
        make_task(db_session, user, status=TaskStatus.scheduled, category="Opportunity Conversion", createdAt=at(3))
    make_task(db_session, user, status=TaskStatus.scheduled, category="People", createdAt=at(3))
    make_task(db_session, user, status=TaskStatus.scheduled, createdAt=at(3))
    make_task(db_session, user, status=TaskStatus.scheduled, category="People", createdAt=at(90))  # outside
    d = run(db_session, user)["domains"]
    assert d["n"] == 5
    assert d["areas"][0] == {"name": "Opportunity Conversion", "count": 3, "share": 60}
    assert {a["name"] for a in d["areas"]} == {"Opportunity Conversion", "People", "No area"}


def test_decisions_match_title_verbs(db_session):
    user = make_user(db_session)
    make_task(db_session, user, status=TaskStatus.scheduled, title="Approve the APAC discount", dueDate=at(-3))
    make_task(db_session, user, status=TaskStatus.scheduled, title="Decide on PCX pricing", dueDate=at(1))
    make_task(db_session, user, status=TaskStatus.scheduled, title="Sign off the OEM terms")
    make_task(db_session, user, status=TaskStatus.scheduled, title="Send the price list")
    make_task(db_session, user, status=TaskStatus.pending, title="Confirm capacity")  # waiting-on
    d = run(db_session, user)["decisions"]
    assert d["n"] == 3
    assert [i["title"] for i in d["items"]] == [
        "Decide on PCX pricing", "Approve the APAC discount", "Sign off the OEM terms"]
    assert d["oldestDue"] == "2026-11-10"


def _sent_draft(db, user, *, thread, sent_at, counterparty, lead=None):
    d = FollowupDraft(userId=user.id, status=FollowupDraftStatus.sent, threadId=thread, sentAt=sent_at,
                      counterpartyEmailOrDomain=counterparty, leadCommitmentId=lead.id if lead else None)
    db.add(d)
    db.flush()
    return d


def test_nudges_reply_rates(db_session):
    user = make_user(db_session)
    # Five nudges; three get a counterparty reply within 48 h, one after, one from someone else.
    for i, reply_after_h in enumerate([2, 20, 47, 60, None]):
        thread = f"t-n{i}"
        _sent_draft(db_session, user, thread=thread, sent_at=at(10), counterparty="acme.com")
        if reply_after_h is not None:
            make_email_processed(db_session, user, thread_id=thread, from_addr="Bob <bob@acme.com>",
                                 processedAt=at(10) + timedelta(hours=reply_after_h))
    make_email_processed(db_session, user, thread_id="t-n4", from_addr="noise@other.com",
                         processedAt=at(10) + timedelta(hours=3))
    _sent_draft(db_session, user, thread="t-young", sent_at=NOW - timedelta(hours=5), counterparty="acme.com")

    # Waiting-on items never nudged: five, one replied within 48 h of being asked.
    for i in range(5):
        c = make_commitment(db_session, user, output_class=OutputClass.counterparty_commitment,
                            status=CommitmentStatus.pending, sourceThreadId=f"t-w{i}",
                            counterpartyEmailOrDomain="acme.com", createdAt=at(9))
        make_task(db_session, user, status=TaskStatus.pending, commitment=c, createdAt=at(9))
        if i == 0:
            make_email_processed(db_session, user, thread_id=f"t-w{i}", from_addr="bob@acme.com",
                                 processedAt=at(9) + timedelta(hours=6))
    nudged = make_commitment(db_session, user, output_class=OutputClass.counterparty_commitment,
                             sourceThreadId="t-x", createdAt=at(9))
    make_task(db_session, user, status=TaskStatus.pending, commitment=nudged, createdAt=at(9))
    _sent_draft(db_session, user, thread="t-x", sent_at=at(60), counterparty=None, lead=nudged)  # outside range

    n = run(db_session, user)["nudges"]
    assert n["afterNudge"] == {"value": 60, "n": 5}
    assert n["noNudge"] == {"value": 20, "n": 5}


def test_load_adds_estimates_and_meetings_against_capacity(db_session):
    user = make_user(db_session, dailyCapacityHours=5)
    monday = date(2026, 11, 16)
    due = lambda d, h=17: datetime(d.year, d.month, d.day, h, tzinfo=timezone.utc)  # noqa: E731
    make_task(db_session, user, status=TaskStatus.scheduled, dueDate=due(monday), estimatedMinutes=120)
    make_task(db_session, user, status=TaskStatus.scheduled, dueDate=due(monday))  # unestimated
    make_task(db_session, user, status=TaskStatus.pending, dueDate=due(monday), estimatedMinutes=600)  # woo
    meetings = {monday: 4.0, monday + timedelta(days=2): 1.5}
    ld = run(db_session, user, meeting_hours=lambda s, e: meetings)["load"]
    assert ld["capacityPerDay"] == 5 and ld["capacityWeek"] == 25
    assert [d["label"] for d in ld["days"]] == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    assert ld["days"][0] == {"date": "2026-11-16", "label": "Mon", "taskHours": 2.0,
                             "meetingHours": 4.0, "hours": 6.0, "over": True}
    assert ld["totalHours"] == 7.5 and ld["unestimated"] == 1 and ld["calendarAvailable"] is True
    assert run(db_session, user)["load"]["calendarAvailable"] is False


def test_hours_by_day_filters_and_clips():
    tz = ZoneInfo("America/Chicago")
    mon, sat = date(2026, 11, 16), date(2026, 11, 21)
    ev = lambda s, e, **kw: {"start": {"dateTime": s}, "end": {"dateTime": e}, **kw}  # noqa: E731
    events = [
        ev("2026-11-16T09:00:00-06:00", "2026-11-16T10:30:00-06:00"),
        ev("2026-11-16T11:00:00-06:00", "2026-11-16T12:00:00-06:00", transparency="transparent"),
        ev("2026-11-16T13:00:00-06:00", "2026-11-16T14:00:00-06:00",
           attendees=[{"email": "me@x.com", "responseStatus": "declined"}]),
        {"start": {"date": "2026-11-17"}, "end": {"date": "2026-11-18"}},  # all-day
        ev("2026-11-18T23:00:00-06:00", "2026-11-19T01:00:00-06:00"),      # crosses midnight
        ev("2026-11-23T09:00:00-06:00", "2026-11-23T10:00:00-06:00"),      # outside range
    ]
    out = hours_by_day(events, tz, mon, sat, "Me@x.com")
    assert out == {mon: 1.5, date(2026, 11, 18): 1.0, date(2026, 11, 19): 1.0}


def test_resolve_tz_and_next_week():
    assert str(resolve_tz("Nope/Zone")) == "UTC"
    assert next_work_week(UTC, NOW) == (date(2026, 11, 16), date(2026, 11, 21))


def test_endpoint_shape_and_validation(client, db_session):
    user = make_user(db_session)  # no Google token → calendar skipped
    headers = auth_headers(user)
    r = client.get("/api/analytics?weeks=8&tz=Europe/Berlin", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["weeks"] == 8 and body["timeZone"] == "Europe/Berlin" and body["minSample"] == 5
    assert len(body["weekly"]) == 8 and body["load"]["calendarAvailable"] is False
    assert client.get("/api/analytics?weeks=3", headers=headers).status_code == 422
    assert client.get("/api/analytics").status_code in (401, 403)


def test_endpoint_404_when_disabled(client, db_session, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "ANALYTICS_API_ENABLED", False)
    user = make_user(db_session)
    assert client.get("/api/analytics", headers=auth_headers(user)).status_code == 404
