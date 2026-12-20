"""Analytics page metrics (docs/specs/analytics/spec.md).

One entry point, `build_analytics`, computes every widget for one user from rows Togi
already stores. Volumes are per-user and small (hundreds of tasks), so rows are loaded
once and counted in Python; no rollup tables.

Day and week boundaries use the viewer's time zone (`tz`), because due dates are stored as
local times (e.g. 17:00 local) and the dashboard compares them by local calendar day.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Dict, Iterable, List, Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import (
    Commitment,
    EmailProcessed,
    FollowupDraft,
    FollowupDraftStatus,
    Task,
    TaskStatus,
    User,
)

MIN_SAMPLE = 5            # decision 002: a rate or average needs at least this many items
MIN_PER_PERSON = 2        # "Slowest to deliver": a person needs this many items
REPLY_WINDOW = timedelta(hours=48)
DEFAULT_CAPACITY_HOURS = 6
DEFAULT_WAIT_WINDOW_DAYS = 7  # mirrors routes/tasks.effective_default_due_days
DECISION_RE = re.compile(r"^\s*(decide|approve|confirm|sign[\s-]?off|choose|pick|select)\b", re.I)
NO_AREA = "No area"

_COMPLETED = TaskStatus.completed.value
_PENDING = TaskStatus.pending.value


def resolve_tz(name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _v(x):
    return getattr(x, "value", x)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_woo(t: Task) -> bool:
    if t.parentId is not None:
        return False
    s = _v(t.status)
    return s == _PENDING or (s == _COMPLETED and t.completedFromStatus == _PENDING)


def is_mine(t: Task) -> bool:
    return t.parentId is None and not is_woo(t)


def _rate(num: int, n: int) -> Optional[int]:
    return round(num / n * 100) if n >= MIN_SAMPLE else None


def _avg(values: Sequence[float]) -> Optional[float]:
    return round(sum(values) / len(values), 1) if len(values) >= MIN_SAMPLE else None


def _delta(now_v, prev_v):
    if now_v is None or prev_v is None:
        return None
    return round(now_v - prev_v, 1)


@dataclass
class Window:
    start: datetime
    end: datetime

    def has(self, dt: Optional[datetime]) -> bool:
        dt = _aware(dt)
        return dt is not None and self.start <= dt < self.end


class _Clock:
    def __init__(self, now: datetime, tz: ZoneInfo, weeks: int):
        self.now = _aware(now)
        self.tz = tz
        self.today = self.now.astimezone(tz).date()
        this_monday = self.today - timedelta(days=self.today.weekday())
        self.mondays = [this_monday - timedelta(weeks=weeks - 1 - i) for i in range(weeks)]
        start = self.at(self.mondays[0])
        self.range = Window(start, self.now + timedelta(microseconds=1))
        self.prev = Window(self.at(self.mondays[0] - timedelta(weeks=weeks)), start)
        self.next_monday = this_monday + timedelta(weeks=1)

    def at(self, d: date) -> datetime:
        return datetime.combine(d, time.min, tzinfo=self.tz)

    def day(self, dt: datetime) -> date:
        return _aware(dt).astimezone(self.tz).date()


# ── widgets ─────────────────────────────────────────────────────────────────


def _on_time(t: Task, clock: _Clock) -> bool:
    return clock.day(t.completedAt) <= clock.day(t.originalDueDate)


def _done_with_due(tasks: Iterable[Task], w: Window) -> List[Task]:
    return [t for t in tasks if is_mine(t) and _v(t.status) == _COMPLETED
            and t.originalDueDate is not None and w.has(t.completedAt)]


def done_on_time(tasks: List[Task], clock: _Clock) -> dict:
    cur, prev = _done_with_due(tasks, clock.range), _done_with_due(tasks, clock.prev)
    on_cur = sum(_on_time(t, clock) for t in cur)
    on_prev = sum(_on_time(t, clock) for t in prev)
    value, prev_value = _rate(on_cur, len(cur)), _rate(on_prev, len(prev))
    return {"value": value, "n": len(cur), "onTime": on_cur,
            "previous": prev_value, "delta": _delta(value, prev_value)}


def weekly_bars(tasks: List[Task], clock: _Clock) -> List[dict]:
    done = _done_with_due(tasks, clock.range)
    out = []
    for i, monday in enumerate(clock.mondays):
        w = Window(clock.at(monday), clock.at(monday + timedelta(weeks=1)))
        wk = [t for t in done if w.has(t.completedAt)]
        on = sum(_on_time(t, clock) for t in wk)
        label = "This wk" if i == len(clock.mondays) - 1 else f"{monday.month}/{monday.day}"
        out.append({"weekStart": monday.isoformat(), "label": label, "onTime": on, "late": len(wk) - on})
    return out


def _open_mine(tasks: Iterable[Task]) -> List[Task]:
    return [t for t in tasks if is_mine(t) and _v(t.status) != _COMPLETED]


def slipped_now(tasks: List[Task], clock: _Clock) -> dict:
    late = [t for t in _open_mine(tasks) if t.dueDate is not None and clock.day(t.dueDate) < clock.today]
    oldest = max(((clock.today - clock.day(t.dueDate)).days for t in late), default=None)
    return {"value": len(late), "oldestDaysLate": oldest}


def _wait_days(t: Task) -> float:
    return (_aware(t.completedAt) - _aware(t.createdAt)).total_seconds() / 86400


def _done_woo(tasks: Iterable[Task], w: Window) -> List[Task]:
    return [t for t in tasks if is_woo(t) and _v(t.status) == _COMPLETED
            and t.completedAt is not None and w.has(t.completedAt)]


def waiting_on_others(tasks: List[Task], clock: _Clock) -> dict:
    cur = [_wait_days(t) for t in _done_woo(tasks, clock.range)]
    prev = [_wait_days(t) for t in _done_woo(tasks, clock.prev)]
    value, prev_value = _avg(cur), _avg(prev)
    return {"value": value, "n": len(cur), "previous": prev_value, "delta": _delta(value, prev_value)}


def _person(t: Task, names: Dict) -> Optional[str]:
    name = names.get(t.commitmentId)
    if name:
        return name.strip()
    blocker = (t.flags or {}).get("blocker") if isinstance(t.flags, dict) else None
    if isinstance(blocker, dict) and blocker.get("personName"):
        return str(blocker["personName"]).strip()
    return None


def slowest(tasks: List[Task], clock: _Clock, names: Dict, window_days: Optional[int]) -> dict:
    by: Dict[str, List[float]] = defaultdict(list)
    for t in _done_woo(tasks, clock.range):
        who = _person(t, names)
        if who:
            by[who].append(_wait_days(t))
    rows = [{"name": k, "days": round(sum(v) / len(v), 1), "n": len(v),
             "overWindow": window_days is not None and sum(v) / len(v) > window_days}
            for k, v in by.items() if len(v) >= MIN_PER_PERSON]
    rows.sort(key=lambda r: -r["days"])
    return {"windowDays": window_days, "people": rows[:5]}


def domains(tasks: List[Task], clock: _Clock) -> dict:
    created = [t for t in tasks if is_mine(t) and clock.range.has(t.createdAt)]
    n = len(created)
    if n < MIN_SAMPLE:
        return {"n": n, "areas": []}
    counts: Dict[str, int] = defaultdict(int)
    for t in created:
        counts[(t.category or "").strip() or NO_AREA] += 1
    areas = [{"name": k, "count": c, "share": round(c / n * 100)} for k, c in counts.items()]
    areas.sort(key=lambda a: (-a["count"], a["name"]))
    return {"n": n, "areas": areas}


def decisions(tasks: List[Task], clock: _Clock) -> dict:
    found = [t for t in _open_mine(tasks) if DECISION_RE.match(t.title or "")]
    found.sort(key=lambda t: (_aware(t.dueDate) is None, _aware(t.dueDate) or clock.now))
    dated = [t for t in found if t.dueDate is not None]
    return {
        "n": len(found),
        "oldestDue": clock.day(dated[0].dueDate).isoformat() if dated else None,
        "items": [{"id": str(t.id), "title": t.title,
                   "dueDate": clock.day(t.dueDate).isoformat() if t.dueDate else None}
                  for t in found[:3]],
    }


def _replied(inbound: Dict[str, List[EmailProcessed]], thread: Optional[str],
             since: datetime, counterparty: Optional[str]) -> bool:
    if not thread:
        return False
    since = _aware(since)
    needle = (counterparty or "").lower()
    for e in inbound.get(thread, ()):
        at = _aware(e.processedAt)
        if since < at <= since + REPLY_WINDOW and (not needle or needle in (e.from_ or "").lower()):
            return True
    return False


def nudges(db: Session, user: User, tasks: List[Task], clock: _Clock) -> dict:
    settled = clock.now - REPLY_WINDOW  # younger items can't be judged yet
    sent_all = db.query(FollowupDraft).filter(
        FollowupDraft.userId == user.id,
        FollowupDraft.status == FollowupDraftStatus.sent,
        FollowupDraft.sentAt.isnot(None),
    ).all()
    nudged_ids = set()
    for d in sent_all:
        if d.leadCommitmentId:
            nudged_ids.add(str(d.leadCommitmentId))
        for cid in d.dependencyIds or []:
            nudged_ids.add(str(cid))
    sent = [d for d in sent_all if clock.range.start <= _aware(d.sentAt) <= settled]

    woo_cids = {t.commitmentId for t in tasks if is_woo(t) and t.commitmentId}
    commitments = []
    if woo_cids:
        commitments = [c for c in db.query(Commitment).filter(Commitment.id.in_(woo_cids)).all()
                       if c.sourceThreadId and str(c.id) not in nudged_ids
                       and clock.range.start <= _aware(c.createdAt) <= settled]

    threads = {d.threadId for d in sent if d.threadId} | {c.sourceThreadId for c in commitments}
    inbound: Dict[str, List[EmailProcessed]] = defaultdict(list)
    if threads:
        for e in db.query(EmailProcessed).filter(
            EmailProcessed.userId == user.id,
            EmailProcessed.kind == "inbox",
            EmailProcessed.threadId.in_(threads),
            EmailProcessed.processedAt >= clock.range.start,
        ).all():
            inbound[e.threadId].append(e)

    after = sum(_replied(inbound, d.threadId, d.sentAt, d.counterpartyEmailOrDomain) for d in sent)
    without = sum(_replied(inbound, c.sourceThreadId, c.createdAt, c.counterpartyEmailOrDomain)
                  for c in commitments)
    return {
        "afterNudge": {"value": _rate(after, len(sent)), "n": len(sent)},
        "noNudge": {"value": _rate(without, len(commitments)), "n": len(commitments)},
    }


MeetingHours = Callable[[date, date], Optional[Dict[date, float]]]


def load(tasks: List[Task], clock: _Clock, capacity: int, meeting_hours: Optional[MeetingHours]) -> dict:
    days = [clock.next_monday + timedelta(days=i) for i in range(5)]
    meetings = meeting_hours(days[0], days[-1] + timedelta(days=1)) if meeting_hours else None
    per_day = []
    unestimated = 0
    for d in days:
        due = [t for t in _open_mine(tasks) if t.dueDate is not None and clock.day(t.dueDate) == d]
        unestimated += sum(1 for t in due if not t.estimatedMinutes)
        task_h = round(sum(t.estimatedMinutes or 0 for t in due) / 60, 1)
        meet_h = round((meetings or {}).get(d, 0.0), 1)
        total = round(task_h + meet_h, 1)
        per_day.append({"date": d.isoformat(), "label": d.strftime("%a"), "taskHours": task_h,
                        "meetingHours": meet_h, "hours": total, "over": total > capacity})
    return {
        "capacityPerDay": capacity,
        "capacityWeek": capacity * 5,
        "totalHours": round(sum(p["hours"] for p in per_day), 1),
        "days": per_day,
        "unestimated": unestimated,
        "calendarAvailable": meetings is not None,
    }


# ── entry point ─────────────────────────────────────────────────────────────


def next_work_week(tz: ZoneInfo, now: Optional[datetime] = None) -> tuple:
    """(Monday, Saturday) of next week in `tz` — the load chart's [start, end) days."""
    today = _aware(now or datetime.now(timezone.utc)).astimezone(tz).date()
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=1)
    return monday, monday + timedelta(days=5)


def wait_window_days(user: User) -> Optional[int]:
    raw = getattr(user, "waitingOnDefaultDueDays", None)
    if raw is None:
        return DEFAULT_WAIT_WINDOW_DAYS
    return raw if raw > 0 else None


def build_analytics(db: Session, user: User, *, weeks: int, tz: ZoneInfo, now: Optional[datetime] = None,
                    meeting_hours: Optional[MeetingHours] = None) -> dict:
    clock = _Clock(now or datetime.now(timezone.utc), tz, weeks)
    # Every widget reads open tasks, or tasks completed/created inside prev+range; skip the rest.
    tasks = db.query(Task).filter(
        Task.userId == user.id, Task.parentId.is_(None),
        or_(Task.status != TaskStatus.completed, Task.completedAt >= clock.prev.start,
            Task.createdAt >= clock.prev.start),
    ).all()

    woo_cids = {t.commitmentId for t in tasks if is_woo(t) and t.commitmentId}
    names = {}
    if woo_cids:
        names = dict(db.query(Commitment.id, Commitment.counterpartyName)
                     .filter(Commitment.id.in_(woo_cids)).all())

    capacity = user.dailyCapacityHours or DEFAULT_CAPACITY_HOURS
    return {
        "weeks": weeks,
        "timeZone": str(tz),
        "minSample": MIN_SAMPLE,
        "rangeStart": clock.mondays[0].isoformat(),
        "doneOnTime": done_on_time(tasks, clock),
        "slippedNow": slipped_now(tasks, clock),
        "waitingOnOthers": waiting_on_others(tasks, clock),
        "weekly": weekly_bars(tasks, clock),
        "domains": domains(tasks, clock),
        "slowest": slowest(tasks, clock, names, wait_window_days(user)),
        "nudges": nudges(db, user, tasks, clock),
        "load": load(tasks, clock, capacity, meeting_hours),
        "decisions": decisions(tasks, clock),
    }
