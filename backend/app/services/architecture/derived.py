"""Introspective fields — status, timings, views, initiative status. Never stored.

Pure functions over plain facts (no ORM, no I/O) so every rule is unit-testable
against the handoff spec's worked examples. Every function takes `now` and ignores
anything timestamped after it, so the same facts answer "what did this look like
on Wednesday at 6pm" — which is also how History-based analytics replay the past.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable

from app.services.architecture.taxonomy import function_for_team

# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------

# Due-change kinds. A holder may tighten a stated date; a later date the holder
# proposes is only a move once the requester accepts it ("agreed_move").
DUE_TIGHTEN = "tighten"
DUE_PROPOSED_MOVE = "proposed_move"
DUE_AGREED_MOVE = "agreed_move"


@dataclass(frozen=True)
class DueChange:
    at: datetime
    new_due: datetime
    kind: str


@dataclass(frozen=True)
class BlockInterval:
    """A waiting-on period. end=None means still blocked."""
    start: datetime
    end: datetime | None = None


@dataclass
class CommitmentFacts:
    id: str
    holder: str | None  # person id; None = unclaimed group ask
    created_at: datetime
    due: datetime | None = None  # due at creation (stated, or inferred and flagged)
    initiative: str | None = None
    mode: str | None = None
    accepted_at: datetime | None = None
    acknowledged_at: datetime | None = None
    done_at: datetime | None = None
    dropped_at: datetime | None = None
    withdrawn_at: datetime | None = None
    due_changes: list[DueChange] = field(default_factory=list)
    blocked: list[BlockInterval] = field(default_factory=list)
    nudges: list[datetime] = field(default_factory=list)
    waiting_on: str | None = None  # commitment (or fan-out parent) id this one waits on
    parent: str | None = None  # fan-out parent / parent commitment id
    is_fanout_parent: bool = False  # the requester's Waiting-on item; never "held work"


@dataclass(frozen=True)
class PersonInfo:
    name: str
    team: str | None = None
    is_internal: bool | None = None


def _seen(ts: datetime | None, now: datetime) -> bool:
    return ts is not None and ts <= now


def _due_change(at: datetime, payload: dict) -> DueChange | None:
    try:
        new_due = datetime.fromisoformat(payload["newDue"])
    except (KeyError, TypeError, ValueError):
        return None
    if new_due.tzinfo is None:
        new_due = new_due.replace(tzinfo=timezone.utc)
    kind = payload.get("kind")
    return DueChange(at=at, new_due=new_due, kind=kind) if kind in (DUE_TIGHTEN, DUE_PROPOSED_MOVE, DUE_AGREED_MOVE) else None


def facts_from_history(
    commitment_id: str,
    holder: str | None,
    created_at: datetime,
    due: datetime | None,
    rows: Iterable[tuple[str, datetime, dict | None]],
    **extra,
) -> CommitmentFacts:
    """Build facts from architecture_history event rows: (eventName, occurredAt, payload).
    Status is arithmetic on History — this is the only bridge between the two."""
    f = CommitmentFacts(id=commitment_id, holder=holder, created_at=created_at, due=due, **extra)
    for name, at, payload in sorted(rows, key=lambda r: r[1]):
        payload = payload or {}
        if name in ("accepted", "acknowledged", "done", "dropped", "withdrawn"):
            if getattr(f, f"{name}_at") is None:  # first occurrence wins
                setattr(f, f"{name}_at", at)
        elif name == "nudge":
            f.nudges.append(at)
        elif name == "blocked":
            f.blocked.append(BlockInterval(start=at))
            f.waiting_on = payload.get("waitingOn", f.waiting_on)
        elif name == "unblocked" and f.blocked and f.blocked[-1].end is None:
            f.blocked[-1] = BlockInterval(start=f.blocked[-1].start, end=at)
        elif name == "due_changed":
            change = _due_change(at, payload)
            if change is not None:  # a malformed row is skipped, never allowed to break every view
                f.due_changes.append(change)
    return f


# ---------------------------------------------------------------------------
# Commitment-level
# ---------------------------------------------------------------------------

OPEN = "open"
SLIPPED = "slipped"
ON_TIME = "on_time"
LATE = "late"
LATE_BLOCKED = "late_blocked"
DROPPED = "dropped"
WITHDRAWN = "withdrawn"
DELIVERED = (ON_TIME, LATE, LATE_BLOCKED)


def effective_due(f: CommitmentFacts, now: datetime) -> datetime | None:
    due = f.due
    for change in sorted(f.due_changes, key=lambda c: c.at):
        if _seen(change.at, now) and change.kind != DUE_PROPOSED_MOVE:
            due = change.new_due
    return due


def is_closed(f: CommitmentFacts, now: datetime) -> bool:
    return any(_seen(ts, now) for ts in (f.done_at, f.dropped_at, f.withdrawn_at))


def is_blocked(f: CommitmentFacts, now: datetime) -> bool:
    return any(b.start <= now and not _seen(b.end, now) for b in f.blocked)


def _late_blocked(f: CommitmentFacts, due: datetime) -> bool:
    """Late, blocked: in waiting-on when the due passed, and delivered within the time
    the holder would otherwise have had (due - block start) after the block cleared."""
    for b in f.blocked:
        end = b.end or f.done_at
        if b.start <= due and end > due:
            return f.done_at - end <= due - b.start
    return False


def status(f: CommitmentFacts, now: datetime) -> str:
    if _seen(f.withdrawn_at, now):
        return WITHDRAWN
    if _seen(f.dropped_at, now):
        return DROPPED
    due = effective_due(f, now)
    if _seen(f.done_at, now):
        if due is None or f.done_at <= due:
            return ON_TIME
        return LATE_BLOCKED if _late_blocked(f, due) else LATE
    if due is not None and now > due:
        return SLIPPED
    return OPEN


def response_time(f: CommitmentFacts, now: datetime) -> timedelta | None:
    return f.acknowledged_at - f.created_at if _seen(f.acknowledged_at, now) else None


def cycle_time(f: CommitmentFacts, now: datetime) -> timedelta | None:
    return f.done_at - f.created_at if _seen(f.done_at, now) else None


def nudge_count(f: CommitmentFacts, now: datetime) -> int:
    """Follow-ups before delivery."""
    cutoff = f.done_at if _seen(f.done_at, now) else now
    return sum(1 for n in f.nudges if n <= cutoff)


def counts_against_holder(f: CommitmentFacts, now: datetime) -> bool:
    """Reliability counts only accepted commitments, and only plain "late"."""
    return _seen(f.accepted_at, now) and status(f, now) == LATE


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def _due_key(f: CommitmentFacts, now: datetime):
    due = effective_due(f, now)
    return (due is None, due or f.created_at, f.created_at)


def _live(commitments: Iterable[CommitmentFacts], now: datetime) -> list[CommitmentFacts]:
    return [c for c in commitments if _seen(c.created_at, now) and not is_closed(c, now)]


def my_commitments(commitments: Iterable[CommitmentFacts], me: str, now: datetime) -> list[CommitmentFacts]:
    """Only what I can act on now: held by me, open, not blocked."""
    mine = [
        c for c in _live(commitments, now)
        if c.holder == me and not c.is_fanout_parent and not is_blocked(c, now)
    ]
    return sorted(mine, key=lambda c: _due_key(c, now))


@dataclass
class WaitingItem:
    waiting_on: CommitmentFacts  # what I'm waiting for (a commitment or a fan-out parent)
    unlocks: CommitmentFacts | None  # the commitment I hold that depends on it
    done: int = 0  # fan-out progress
    total: int = 0
    outstanding: list[str] = field(default_factory=list)  # holder ids still open


def waiting_on_others(commitments: list[CommitmentFacts], me: str, now: datetime) -> list[WaitingItem]:
    by_id = {c.id: c for c in commitments}
    items: list[WaitingItem] = []
    covered: set[str] = set()
    for c in _live(commitments, now):
        if c.holder == me and not c.is_fanout_parent and is_blocked(c, now) and c.waiting_on in by_id:
            target = by_id[c.waiting_on]
            items.append(WaitingItem(waiting_on=target, unlocks=c))
            covered.add(target.id)
    for c in _live(commitments, now):
        if c.is_fanout_parent and c.holder == me and c.id not in covered:
            items.append(WaitingItem(waiting_on=c, unlocks=None))
    for item in items:
        if item.waiting_on.is_fanout_parent:
            children = [c for c in commitments if c.parent == item.waiting_on.id and _seen(c.created_at, now)]
            item.total = len(children)
            item.done = sum(1 for c in children if is_closed(c, now))
            item.outstanding = [c.holder for c in children if not is_closed(c, now)]
    return items


def decide_queue(commitments: list[CommitmentFacts], me: str, now: datetime) -> list[tuple[CommitmentFacts, list[CommitmentFacts]]]:
    """Leader filter: each open Decide I hold, with the commitments waiting behind it,
    most-blocking first."""
    live = _live(commitments, now)
    queue = [
        (c, [w for w in live if w.waiting_on == c.id and is_blocked(w, now)])
        for c in my_commitments(commitments, me, now) if c.mode == "Decide"
    ]
    return sorted(queue, key=lambda q: (-len(q[1]), _due_key(q[0], now)))


# ---------------------------------------------------------------------------
# Initiative status — "who is the ball with", relative to the owner
# ---------------------------------------------------------------------------

ME = "me"
MY_TEAM = "my_team"
ANOTHER_TEAM = "another_team"
COUNTERPARTY = "counterparty"
UNCLAIMED = "unclaimed"  # not in the spec's five values: a group ask nobody claimed
NOTHING_OPEN = "nothing_open"

_LABELS = {
    ME: "waiting on me",
    MY_TEAM: "waiting on my team",
    ANOTHER_TEAM: "waiting on another team",
    COUNTERPARTY: "waiting on the customer or counterparty",
    UNCLAIMED: "waiting on someone to claim it",
    NOTHING_OPEN: "nothing open",
}


@dataclass(frozen=True)
class StatusStep:
    relation: str
    holders: tuple[str, ...] = ()  # person ids, empty for ME


@dataclass
class InitiativeStatus:
    steps: list[StatusStep]

    @property
    def value(self) -> str:
        return self.steps[0].relation

    def render(self, people: dict[str, PersonInfo]) -> str:
        parts = []
        for step in self.steps:
            label = _LABELS[step.relation] if not parts else _LABELS[step.relation].removeprefix("waiting on ")
            if step.holders and step.relation != ME:
                label += " (" + ", ".join(people[h].name if h in people else h for h in step.holders) + ")"
            parts.append(label)
        return ", then ".join(parts)


def _relation(holder: str | None, owner: str, people: dict[str, PersonInfo]) -> str:
    if holder is None:
        return UNCLAIMED
    if holder == owner:
        return ME
    person, owner_info = people.get(holder), people.get(owner)
    if person is None or person.is_internal is False:
        return COUNTERPARTY
    mine, theirs = owner_info and function_for_team(owner_info.team), function_for_team(person.team)
    if mine and theirs:
        return MY_TEAM if mine == theirs else ANOTHER_TEAM
    return MY_TEAM if owner_info and owner_info.team and owner_info.team == person.team else ANOTHER_TEAM


def initiative_status(
    commitments: list[CommitmentFacts], owner: str, people: dict[str, PersonInfo], now: datetime,
) -> InitiativeStatus:
    """Earliest-due open commitment not itself blocked; resolve its holder relative to
    the owner; then follow whatever waits on it to show the chain."""
    live = [c for c in _live(commitments, now) if not c.is_fanout_parent]
    if not live:
        return InitiativeStatus(steps=[StatusStep(NOTHING_OPEN)])
    actionable = [c for c in live if not is_blocked(c, now)] or live
    current = min(actionable, key=lambda c: _due_key(c, now))
    group = [c for c in actionable if current.parent and c.parent == current.parent] or [current]

    steps: list[StatusStep] = []
    seen: set[str] = set()
    while group and len(steps) < 10:
        relation = _relation(group[0].holder, owner, people)
        holders = tuple(dict.fromkeys(c.holder for c in group if c.holder and c.holder != owner))
        steps.append(StatusStep(relation, holders if relation != ME else ()))
        seen.update(c.id for c in group)
        targets = {c.id for c in group} | {c.parent for c in group if c.parent}
        waiting = [c for c in live if c.waiting_on in targets and c.id not in seen]
        group = [min(waiting, key=lambda c: _due_key(c, now))] if waiting else []
    return InitiativeStatus(steps=steps)


def recurrence_misses(instances: Iterable[CommitmentFacts], now: datetime) -> dict[str, int]:
    """Operation instances not done on time, per holder."""
    misses: dict[str, int] = {}
    for c in instances:
        if c.holder and status(c, now) in (LATE, LATE_BLOCKED, SLIPPED):
            misses[c.holder] = misses.get(c.holder, 0) + 1
    return misses
