"""SEC-6: purge_expired_content, prompt-capture opt-in, beat schedule."""
import uuid
from datetime import datetime, timedelta, timezone

from celery.schedules import crontab
from sqlalchemy import text

from app.config import settings
from app.jobs.celery_app import celery_app
from app.models import FollowupDraft, MeetingProcessed, ModelInvocation, User
from app.services.ai.invocation_capture import write_invocation_row
from app.services.retention import purge_expired_content
from tests.factories import auth_headers, make_model_invocation, make_user

NOW = datetime.now(timezone.utc)


def _ago(days):
    return NOW - timedelta(days=days)


def _meeting(db, user, days, transcript="secret transcript"):
    m = MeetingProcessed(userId=user.id, meetingId=uuid.uuid4().hex, meetingName="m",
                         transcript=transcript, processedAt=_ago(days))
    db.add(m)
    db.flush()
    return m


def _draft(db, user, status, days):
    d = FollowupDraft(userId=user.id, status=status, body="hello", updatedAt=_ago(days))
    db.add(d)
    db.flush()
    return d


def test_model_invocations_text_nulled_after_window_metadata_kept(db_session):
    user = make_user(db_session)
    old = make_model_invocation(db_session, user, prompt_text="P", response_text="R",
                                createdAt=_ago(31), latencyMs=12)
    fresh = make_model_invocation(db_session, user, prompt_text="P", response_text="R", createdAt=_ago(29))
    counts = purge_expired_content(db_session, now=NOW)
    db_session.expire_all()
    assert counts["model_invocations"] == 1
    old = db_session.get(ModelInvocation, old.id)
    assert old.promptText is None and old.responseText is None
    assert old.latencyMs == 12  # metadata row kept
    fresh = db_session.get(ModelInvocation, fresh.id)
    assert fresh.promptText == "P" and fresh.responseText == "R"


def test_meeting_transcript_nulled_after_7_days(db_session):
    user = make_user(db_session)
    old, fresh = _meeting(db_session, user, 8), _meeting(db_session, user, 6)
    purge_expired_content(db_session, now=NOW)
    db_session.expire_all()
    assert db_session.get(MeetingProcessed, old.id).transcript is None
    assert db_session.get(MeetingProcessed, fresh.id).transcript == "secret transcript"


def test_followup_drafts_only_inactive_deleted_after_30_days(db_session):
    user = make_user(db_session)
    old_rejected = _draft(db_session, user, "rejected", 31)
    old_sent = _draft(db_session, user, "sent", 31)
    old_superseded = _draft(db_session, user, "superseded", 31)
    old_ready = _draft(db_session, user, "ready", 90)
    new_sent = _draft(db_session, user, "sent", 5)
    ids = [old_rejected.id, old_sent.id, old_superseded.id]
    old_ready_id, new_sent_id = old_ready.id, new_sent.id
    purge_expired_content(db_session, now=NOW)
    db_session.expire_all()
    assert db_session.query(FollowupDraft).filter(FollowupDraft.id.in_(ids)).count() == 0
    assert db_session.get(FollowupDraft, old_ready_id) is not None
    assert db_session.get(FollowupDraft, new_sent_id) is not None


def test_agent_chat_messages_deleted_after_30_days(db_session):
    for ddl in (
        'CREATE TABLE IF NOT EXISTS agent_chat_sessions (id uuid PRIMARY KEY, "userId" uuid, '
        'title text, "updatedAt" timestamptz DEFAULT now())',
        'CREATE TABLE IF NOT EXISTS agent_chat_messages (id uuid PRIMARY KEY, "sessionId" uuid, '
        'content text, "createdAt" timestamptz DEFAULT now())',
        'CREATE TABLE IF NOT EXISTS agent_actions (id uuid PRIMARY KEY, "sessionId" uuid, '
        '"messageId" uuid, "createdAt" timestamptz DEFAULT now())',
    ):
        db_session.execute(text(ddl))
    sid, old_m, new_m = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db_session.execute(text('INSERT INTO agent_chat_sessions (id, "updatedAt") VALUES (:s, :t)'),
                       {"s": sid, "t": _ago(40)})
    msg = 'INSERT INTO agent_chat_messages (id, "sessionId", "createdAt") VALUES (:i, :s, :t)'
    db_session.execute(text(msg), {"i": old_m, "s": sid, "t": _ago(31)})
    db_session.execute(text(msg), {"i": new_m, "s": sid, "t": _ago(1)})
    db_session.execute(text('INSERT INTO agent_actions (id, "sessionId", "messageId", "createdAt") '
                            'VALUES (:i, :s, :m, :t)'), {"i": uuid.uuid4(), "s": sid, "m": old_m, "t": _ago(31)})
    counts = purge_expired_content(db_session, now=NOW)
    left = {r[0] for r in db_session.execute(text("SELECT id FROM agent_chat_messages"))}
    assert counts["agent_chat_messages"] == 1
    assert old_m not in left and new_m in left
    assert db_session.execute(text("SELECT count(*) FROM agent_actions")).scalar() == 0
    # session still has a recent message: kept
    assert db_session.execute(text("SELECT count(*) FROM agent_chat_sessions")).scalar() == 1


def test_batching_processes_every_row(db_session, monkeypatch):
    monkeypatch.setattr(settings, "RETENTION_BATCH_SIZE", 2)
    user = make_user(db_session)
    rows = [make_model_invocation(db_session, user, createdAt=_ago(40)) for _ in range(5)]
    ids = [r.id for r in rows]
    assert purge_expired_content(db_session, now=NOW)["model_invocations"] == 5
    db_session.expire_all()
    assert all(db_session.get(ModelInvocation, i).promptText is None for i in ids)


def test_windows_are_config_values(db_session, monkeypatch):
    monkeypatch.setattr(settings, "RETENTION_PROMPT_DAYS", 3)
    user = make_user(db_session)
    inv = make_model_invocation(db_session, user, createdAt=_ago(4))
    inv_id = inv.id
    purge_expired_content(db_session, now=NOW)
    db_session.expire_all()
    assert db_session.get(ModelInvocation, inv_id).promptText is None


def test_purge_task_in_beat_schedule_daily():
    entry = celery_app.conf.beat_schedule["purge-expired-content"]
    assert entry["task"] == "app.jobs.tasks.purge_expired_content"
    assert entry["schedule"] == crontab(hour=3, minute=0)


def test_purge_off_by_default():
    # Founders keep the history until the windows are decided (decision 001 pending).
    from app.config import Settings
    assert Settings.model_fields["RETENTION_PURGE_ENABLED"].default is False


def test_kill_switch_skips_purge(monkeypatch):
    from app.jobs import tasks
    monkeypatch.setattr(settings, "RETENTION_PURGE_ENABLED", False)
    assert tasks.purge_expired_content() == {}


# --- prompt-capture opt-in ---

def _write(db, user):
    return write_invocation_row(
        db, user_id=user.id, call_site="detect_commitments", prompt_version="v",
        prompt_text="email body", response_text="resp", model_name="m", latency_ms=5,
    )


def test_new_user_default_is_opted_out(db_session):
    u = User(email="new@customer.com", name="N")
    db_session.add(u)
    db_session.flush()
    assert u.promptCaptureOptIn is False


def test_capture_stores_text_only_when_opted_in(db_session, monkeypatch):
    monkeypatch.setattr(settings, "MOCK_GEMINI", False)
    opted_in = make_user(db_session)
    opted_out = make_user(db_session, email="c@customer.com", promptCaptureOptIn=False)
    row_in, row_out = _write(db_session, opted_in), _write(db_session, opted_out)
    assert row_in.promptText == "email body" and row_in.responseText == "resp"
    assert row_out is not None and row_out.promptText is None and row_out.responseText is None
    assert row_out.latencyMs == 5


def test_patch_me_toggles_opt_in_without_resetting_due_days(client, db_session):
    user = make_user(db_session, promptCaptureOptIn=False, waitingOnDefaultDueDays=3)
    db_session.commit()
    r = client.patch("/api/auth/me", json={"promptCaptureOptIn": True}, headers=auth_headers(user))
    assert r.status_code == 200, r.text
    assert r.json()["promptCaptureOptIn"] is True
    assert r.json()["waitingOnDefaultDueDays"] == 3


def test_one_failing_step_does_not_skip_the_rest(db_session, monkeypatch):
    from app.services import retention

    def boom(db, cutoff):
        raise RuntimeError("table locked")

    # The failing step's rollback would also discard rows this test inserted inside its own
    # transaction, so assert on which steps ran, not on data.
    monkeypatch.setattr(retention, "purge_followup_drafts", boom)
    counts = retention.purge_expired_content(db_session, now=NOW)
    assert "followup_drafts" not in counts
    assert {"model_invocations", "meetings_processed", "agent_chat_messages"} <= set(counts)
