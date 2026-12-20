"""Awaiting-detail endpoint — unit tests for history mapping + composite payload.

SQLAlchemy-mock tests (no DB), mirroring test_followup_execution.
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    FollowupDraft,
    FollowupDraftStatus,
    Task,
)
from app.routes.tasks import _event_to_history_text, _parse_iso, get_awaiting_detail

NOW = datetime(2026, 6, 7, 12, 0, tzinfo=timezone.utc)


def _mk_user():
    u = MagicMock()
    u.id = uuid.uuid4()
    return u


def _mk_task(*, commitment_id=None, flags=None):
    t = MagicMock(spec=Task)
    t.id = uuid.uuid4()
    t.commitmentId = commitment_id
    t.flags = flags
    t.createdAt = NOW - timedelta(days=10)
    return t


def _mk_event(evt_type, payload=None, at=None):
    e = MagicMock(spec=CommitmentEventLog)
    e.eventType = evt_type
    e.payload = payload or {}
    e.createdAt = at or NOW
    return e


def _mk_draft(status, *, sent_at=None, generated_at=None, subject="Sub", body="Body"):
    d = MagicMock(spec=FollowupDraft)
    d.status = status
    d.sentAt = sent_at
    d.generatedAt = generated_at or NOW
    d.subject = subject
    d.body = body
    return d


def _mk_db(task, events=None, drafts=None, commitment=None):
    """db.query(Model) routed per model class."""
    db = MagicMock()

    def query_side_effect(model):
        chain = MagicMock()
        if model is Task:
            chain.filter.return_value.first.return_value = task
        elif model is CommitmentEventLog:
            chain.filter.return_value.order_by.return_value.all.return_value = events or []
        elif model is FollowupDraft:
            chain.filter.return_value.order_by.return_value.all.return_value = drafts or []
        elif model is Commitment:
            chain.filter.return_value.first.return_value = commitment
        return chain

    db.query.side_effect = query_side_effect
    return db


def _run(coro):
    return asyncio.run(coro)


class TestEventToHistoryText:
    def test_follow_up_sent_numbering(self):
        assert _event_to_history_text("follow_up_sent", {"prior_follow_up_count": 0}) == "Follow-up #1 sent"
        assert _event_to_history_text("follow_up_sent", {"prior_follow_up_count": 2}) == "Follow-up #3 sent"
        assert _event_to_history_text("follow_up_sent", {}) == "Follow-up sent"

    def test_cosmetic_update_skipped(self):
        assert _event_to_history_text("counterparty_record_updated", {"meaningful": False}) is None

    def test_due_date_diff(self):
        out = _event_to_history_text(
            "counterparty_record_updated",
            {"diff": {"due_date": {"after": "2026-06-19"}}},
        )
        assert out == "Due date updated to 2026-06-19"

    def test_internal_events_skipped(self):
        assert _event_to_history_text("priority_scored", {}) is None
        assert _event_to_history_text("composition_decision", {}) is None


class TestParseIso:
    def test_z_suffix(self):
        dt = _parse_iso("2026-06-01T10:00:00Z")
        assert dt == datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)

    def test_naive_coerced_to_utc(self):
        dt = _parse_iso("2026-06-01T10:00:00")
        assert dt.tzinfo is not None

    def test_invalid_returns_none(self):
        assert _parse_iso("not-a-date") is None
        assert _parse_iso(None) is None


class TestAwaitingDetailFlagsOnly:
    """Task without commitmentId — synthesized timeline from flags."""

    def test_synthesized_history(self):
        paused_at = (NOW - timedelta(days=3)).isoformat()
        task = _mk_task(flags={
            "pendingSince": paused_at,
            "blocker": {"text": "API integration review", "personName": "James Chen", "setAt": paused_at},
        })
        user = _mk_user()
        db = _mk_db(task)

        resp = _run(get_awaiting_detail(task.id, current_user=user, db=db))

        assert resp.taskId == task.id
        texts = [h.text for h in resp.history]
        assert "Paused — waiting on James Chen" in texts
        assert resp.followUps == []
        assert resp.escalations == []
        assert resp.followUpsSent == 0
        assert resp.followUpDraftReady is False

    def test_no_flags_falls_back_to_created(self):
        task = _mk_task(flags=None)
        db = _mk_db(task)

        resp = _run(get_awaiting_detail(task.id, current_user=_mk_user(), db=db))

        assert [h.text for h in resp.history] == ["Task created"]


class TestAwaitingDetailWithCommitment:
    def test_full_payload(self):
        cid = uuid.uuid4()
        paused_at = (NOW - timedelta(days=2)).isoformat()
        task = _mk_task(commitment_id=cid, flags={
            "pendingSince": paused_at,
            "blocker": {"text": "sign off on terms", "personName": "Roche Legal", "setAt": paused_at},
        })
        events = [
            _mk_event(CommitmentEventType.detected, at=NOW - timedelta(days=9)),
            _mk_event(CommitmentEventType.priority_scored, at=NOW - timedelta(days=9)),  # skipped
            _mk_event(CommitmentEventType.follow_up_sent,
                      {"prior_follow_up_count": 0}, at=NOW - timedelta(days=5)),
            _mk_event(CommitmentEventType.follow_up_sent,
                      {"prior_follow_up_count": 1}, at=NOW - timedelta(days=1)),
        ]
        drafts = [
            _mk_draft(FollowupDraftStatus.sent, sent_at=NOW - timedelta(days=5)),
            _mk_draft(FollowupDraftStatus.sent, sent_at=NOW - timedelta(days=1)),
            _mk_draft(FollowupDraftStatus.ready, generated_at=NOW),
        ]
        commitment = MagicMock(spec=Commitment)
        commitment.priorFollowUpCount = 3  # manual follow-up counted too
        commitment.status = CommitmentStatus.pending  # the lead is current → the ready draft shows
        db = _mk_db(task, events=events, drafts=drafts, commitment=commitment)

        resp = _run(get_awaiting_detail(task.id, current_user=_mk_user(), db=db))

        texts = [h.text for h in resp.history]
        # Rollout 06 (ENABLE_UI_V14 on by default): the v14 Activity list has no
        # "Commitment detected" entry — creation is implied.
        assert texts == [
            "Follow-up #1 sent",
            "Paused — waiting on Roche Legal",
            "Follow-up #2 sent",
        ]
        assert [f.status for f in resp.followUps] == ["sent", "sent", "drafted"]
        assert resp.followUpsSent == 3  # max(drafts sent=2, priorFollowUpCount=3)
        assert resp.followUpDraftReady is True
        assert resp.escalations == []

    def test_404_when_task_missing(self):
        db = _mk_db(task=None)
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            _run(get_awaiting_detail(uuid.uuid4(), current_user=_mk_user(), db=db))
        assert exc.value.status_code == 404
