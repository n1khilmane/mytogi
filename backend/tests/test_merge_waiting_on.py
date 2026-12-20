"""Unit tests for the counterparty (waiting-on) merge planner.

Covers _plan_waiting_on_merge keeper-selection + merged-description logic without a DB
(the endpoint's persistence is exercised via the app in integration; this pins the pure
decision that governs which row survives and what text it gets).
"""
from __future__ import annotations

import types
import uuid
from datetime import datetime, timezone

from app.routes.commitments import _plan_waiting_on_merge

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)


def c(desc, *, minutes_old, cid=None):
    """A stand-in commitment: createdAt = NOW - minutes_old (older = smaller)."""
    from datetime import timedelta
    return types.SimpleNamespace(
        id=cid or uuid.uuid4(),
        description=desc,
        createdAt=NOW - timedelta(minutes=minutes_old),
    )


def test_keeper_is_earliest_with_open_task():
    a = c("Reply with analog outputs", minutes_old=10)   # earliest overall, no task
    b = c("Confirm daisy-chaining", minutes_old=5)        # has task
    keeper, others, _ = _plan_waiting_on_merge([a, b], {b.id}, NOW)
    assert keeper.id == b.id                              # task-backed wins over earlier
    assert [o.id for o in others] == [a.id]


def test_keeper_falls_back_to_earliest_when_none_has_task():
    a = c("older", minutes_old=10)
    b = c("newer", minutes_old=5)
    keeper, others, _ = _plan_waiting_on_merge([b, a], set(), NOW)
    assert keeper.id == a.id                              # earliest overall
    assert [o.id for o in others] == [b.id]


def test_earliest_task_backed_when_multiple_have_tasks():
    a = c("a", minutes_old=10)
    b = c("b", minutes_old=8)
    d = c("d", minutes_old=6)
    keeper, others, _ = _plan_waiting_on_merge([a, b, d], {b.id, d.id}, NOW)
    assert keeper.id == b.id                              # earliest AMONG task-backed
    assert {o.id for o in others} == {a.id, d.id}


def test_merged_description_joins_distinct_in_reading_order():
    a = c("Reply with desired number of analog outputs", minutes_old=10)
    b = c("Confirm if daisy-chaining reaches 4 outputs", minutes_old=8)
    dup = c("Reply with desired number of analog outputs", minutes_old=6)  # exact dup text
    _, _, desc = _plan_waiting_on_merge([a, b, dup], set(), NOW)
    assert desc == (
        "Reply with desired number of analog outputs; "
        "Confirm if daisy-chaining reaches 4 outputs"
    )


def test_merged_description_capped_at_300():
    # Distinct long strings so the join (600+ chars) actually exceeds the cap.
    longs = [c(chr(ord("a") + i) * 200, minutes_old=10 - i, cid=uuid.uuid4()) for i in range(3)]
    _, _, desc = _plan_waiting_on_merge(longs, set(), NOW)
    assert len(desc) == 300


def test_deterministic_tie_break_on_id_when_same_createdAt():
    id_lo = uuid.UUID(int=1)
    id_hi = uuid.UUID(int=2)
    a = c("a", minutes_old=5, cid=id_hi)
    b = c("b", minutes_old=5, cid=id_lo)  # same time, smaller id
    keeper, _, _ = _plan_waiting_on_merge([a, b], set(), NOW)
    assert keeper.id == id_lo
