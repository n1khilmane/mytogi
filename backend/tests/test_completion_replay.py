"""Gate/timing logic of scripts/completion_replay.py (pure; no DB or Gmail)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.models import CommitmentStatus, CounterpartyKind, OutputClass
from scripts.completion_replay import evaluate_outbound_gates, timing_findings


def _db():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None  # no PersonEntity
    return db


def _c(**kw):
    base = dict(status=CommitmentStatus.pending, outputClass=OutputClass.user_commitment,
                counterpartyKind=CounterpartyKind.external, counterpartyEmailOrDomain="bob@acme.com",
                sourceThreadId="t1", userId="u1", acceptedAt=datetime.now(timezone.utc), closureSuppressed=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _msg(**kw):
    m = {"id": "m1", "thread_id": "t1", "recipients": ["bob@acme.com"], "body": "done"}
    m.update(kw)
    return m


def _failed(checks):
    return [c["step"] for c in checks if c["ok"] is False]


def test_happy_path_all_pass():
    assert _failed(evaluate_outbound_gates(_db(), _c(), _msg(), ["me.com"], include_internal=True)) == []


def test_sentinel_counterparty_dropped():
    c = _c(counterpartyKind=CounterpartyKind.sentinel, counterpartyEmailOrDomain="__internal__")
    f = _failed(evaluate_outbound_gates(_db(), c, _msg(), ["me.com"], include_internal=True))
    assert "counterparty_not_sentinel" in f and "recipient_matches_counterparty" in f


def test_different_person_same_domain_dropped():
    f = _failed(evaluate_outbound_gates(_db(), _c(), _msg(recipients=["alice@acme.com"]), ["me.com"],
                                        include_internal=True))
    assert f == ["recipient_matches_counterparty"]


def test_out_of_thread_unaccepted_dropped():
    c = _c(acceptedAt=None)
    f = _failed(evaluate_outbound_gates(_db(), c, _msg(thread_id="other"), ["me.com"], include_internal=True))
    assert f == ["thread_acceptance_scope"]


def test_internal_only_skipped_when_flag_off():
    c = _c(counterpartyEmailOrDomain="bob@me.com")
    f = _failed(evaluate_outbound_gates(_db(), c, _msg(recipients=["bob@me.com"]), ["me.com"],
                                        include_internal=False))
    assert "not_internal_only_skip" in f


def test_empty_body_flagged():
    f = _failed(evaluate_outbound_gates(_db(), _c(), _msg(body=""), ["me.com"], include_internal=True))
    assert f == ["has_body_and_recipients"]


def test_timing_reply_processed_before_commitment():
    now = datetime.now(timezone.utc)
    f = _failed(timing_findings(now, now - timedelta(minutes=5), now - timedelta(minutes=4)))
    assert f == ["commitment_created_before_reply", "reply_processed_after_commitment_existed"]
    assert _failed(timing_findings(now, now + timedelta(minutes=1), now + timedelta(minutes=2))) == []


def test_replay_case_db_only_with_fake_select():
    from scripts.completion_replay import replay_case

    def select(sql):
        if "FROM suggestion_feedback" in sql:
            return [{"ticketNumber": 473, "feedbackType": "false_negative", "reasonCategory": "missed_completion",
                     "reasonText": "User marked done via email abc123 - Togi missed the completion.",
                     "createdAt": "2026-10-05T10:00:00+00:00", "userId": "u1", "commitmentId": "c1"}]
        if "FROM users" in sql:
            return [{"id": "u1", "email": "owner@example.com", "settings": None}]
        if "FROM commitments" in sql:
            return [{"id": "c1", "userId": "u1", "title": "t", "description": "d", "status": "pending",
                     "outputClass": "user_commitment", "counterpartyKind": "sentinel",
                     "counterpartyEmailOrDomain": "__internal__", "sourceThreadId": "t1",
                     "createdAt": "2026-10-05T09:00:00+00:00"}]
        if "FROM emails_processed" in sql and "abc123" in sql:
            return [{"kind": "sent", "threadId": "t1", "processedAt": "2026-10-05T08:59:00+00:00",
                     "subject": "Re: x"}]
        return []

    rep = replay_case(select, ticket=473)
    assert rep["message_id"] == "abc123"
    assert rep["commitment"]["counterpartyKind"] == "sentinel"
    assert rep["completing_email_ingested"] is True
    assert [t["step"] for t in rep["timing_checks"] if t["ok"] is False] == [
        "reply_processed_after_commitment_existed"]
    assert "gate_checks" not in rep and "--gmail" in rep["note"]


def test_replay_case_refuses_before_reading_when_user_outside_allowlist():
    from scripts.completion_replay import replay_case
    seen = []

    def select(sql):
        seen.append(sql)
        if "FROM suggestion_feedback" in sql:
            return [{"ticketNumber": 9, "reasonText": "", "userId": "u2", "commitmentId": "c1"}]
        if "FROM users" in sql:
            return [{"id": "u2", "email": "stranger@example.com"}]
        raise AssertionError(f"read past the allowlist check: {sql}")

    rep = replay_case(select, ticket=9, use_gmail=True, run_llm=True, allowed=("owner@example.com",))
    assert "allowlist" in rep["error"] and len(seen) == 2


def test_replay_case_refuses_unknown_user():
    from scripts.completion_replay import replay_case
    rep = replay_case(lambda sql: [], message_id="m1", user_email="nobody@example.com",
                      allowed=("owner@example.com",))
    assert "allowlist" in rep["error"]
