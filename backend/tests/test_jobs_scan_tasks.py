"""Unit tests for the periodic scan tasks in app/jobs/tasks.py.

Pure unit tests: Redis, the DB session and the per-user scan functions are
patched, so no Postgres / Redis is needed.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest


class _FakeRedis:
    def __init__(self):
        self.store = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def delete(self, key):
        self.store.pop(key, None)


def _fake_db_with_users(users):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = users
    return db


@pytest.fixture
def fake_redis():
    return _FakeRedis()


def _user(**kw):
    base = dict(id=uuid4(), email="u@example.com", googleAccessToken="tok", sentBackfillStatus="complete")
    base.update(kw)
    return SimpleNamespace(**base)


class TestScanEmailsBatch:
    def test_reports_duration_and_totals(self, fake_redis):
        from app.jobs import tasks

        users = [_user(), _user()]
        db = _fake_db_with_users(users)

        async def fake_scan(user_id, _db):
            return {"processed": 2, "suggestionsCreated": 1}

        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db", return_value=db), \
             patch.object(tasks, "scan_emails_for_user", side_effect=fake_scan):
            result = tasks.scan_emails()

        assert result["users"] == 2
        assert result["processed"] == 4
        assert result["suggestions"] == 2
        assert isinstance(result["duration_s"], float)
        assert result["duration_s"] >= 0
        # Lock released after the batch.
        assert "togi:lock:scan_emails" not in fake_redis.store

    def test_skips_when_lock_held(self, fake_redis):
        from app.jobs import tasks

        fake_redis.store["togi:lock:scan_emails"] = "1"
        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db") as get_db:
            result = tasks.scan_emails()

        assert result == {"skipped": True, "reason": "scan_already_running"}
        get_db.assert_not_called()


class TestScanFanout:
    def test_scan_emails_enqueues_one_task_per_user_when_flag_on(self):
        from app.jobs import tasks

        users = [_user(), _user(), _user()]
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [(u.id,) for u in users]

        with patch.object(tasks.settings, "ENABLE_SCAN_FANOUT", True), \
             patch.object(tasks, "get_db", return_value=db), \
             patch.object(tasks.scan_user, "apply_async") as apply_async, \
             patch.object(tasks, "_redis") as redis_factory:
            result = tasks.scan_emails()

        assert result == {"users": 3, "enqueued": 3, "fanout": True}
        assert apply_async.call_count == 3
        enqueued = {call.kwargs["args"][0] for call in apply_async.call_args_list}
        assert enqueued == {str(u.id) for u in users}
        assert all(call.kwargs["expires"] == tasks.settings.EMAIL_SCAN_INTERVAL_SECONDS * 3
                   for call in apply_async.call_args_list)
        redis_factory.assert_not_called()  # no global lock on the fan-out path

    def test_scan_sent_emails_is_noop_when_flag_on(self):
        from app.jobs import tasks

        with patch.object(tasks.settings, "ENABLE_SCAN_FANOUT", True), \
             patch.object(tasks, "get_db") as get_db:
            result = tasks.scan_sent_emails()

        assert result == {"skipped": True, "reason": "folded_into_scan_user"}
        get_db.assert_not_called()

    def test_scan_user_routed_to_scan_queue(self):
        from app.jobs.celery_app import celery_app

        # Default queue name untouched: a worker started without -Q behaves as before.
        assert celery_app.conf.task_default_queue == "celery"
        assert celery_app.conf.task_routes == {"app.jobs.tasks.scan_user": {"queue": "scan"}}


class TestScanUser:
    def test_runs_inbox_scan_and_sent_refresh_under_lock(self, fake_redis):
        from app.jobs import tasks

        user = _user()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = user
        seen_locks = []

        async def fake_scan(user_id, _db):
            seen_locks.append(dict(fake_redis.store))
            return {"processed": 1, "suggestionsCreated": 1}

        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db", return_value=db), \
             patch.object(tasks, "scan_emails_for_user", side_effect=fake_scan), \
             patch.object(tasks, "_scan_sent_for_user", return_value=2) as sent:
            result = tasks.scan_user(str(user.id))

        assert result["processed"] == 1
        assert result["suggestions"] == 1
        assert result["sent_domains"] == 2
        assert result["duration_s"] >= 0
        sent.assert_called_once_with(db, user)
        # Lock held during the scan, released afterwards.
        assert f"togi:lock:scan:{user.id}" in seen_locks[0]
        assert f"togi:lock:scan:{user.id}" not in fake_redis.store
        db.close.assert_called_once()

    def test_skips_sent_refresh_when_backfill_incomplete(self, fake_redis):
        from app.jobs import tasks

        user = _user(sentBackfillStatus="pending")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = user

        async def fake_scan(user_id, _db):
            return {"processed": 0, "suggestionsCreated": 0}

        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db", return_value=db), \
             patch.object(tasks, "scan_emails_for_user", side_effect=fake_scan), \
             patch.object(tasks, "_scan_sent_for_user") as sent:
            result = tasks.scan_user(str(user.id))

        sent.assert_not_called()
        assert "sent_domains" not in result

    def test_skips_when_user_lock_held(self, fake_redis):
        from app.jobs import tasks

        user_id = str(uuid4())
        fake_redis.store[f"togi:lock:scan:{user_id}"] = "1"
        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db") as get_db:
            result = tasks.scan_user(user_id)

        assert result["skipped"] is True
        get_db.assert_not_called()

    def test_scan_error_is_reported_not_raised_and_lock_released(self, fake_redis):
        from app.jobs import tasks

        user = _user()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = user

        async def boom(user_id, _db):
            raise RuntimeError("gmail down")

        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db", return_value=db), \
             patch.object(tasks, "scan_emails_for_user", side_effect=boom), \
             patch.object(tasks, "_scan_sent_for_user", return_value=0) as sent:
            result = tasks.scan_user(str(user.id))

        assert result["error"] == "gmail down"
        sent.assert_called_once()  # sent refresh still runs after an inbox failure
        assert f"togi:lock:scan:{user.id}" not in fake_redis.store

    def test_skips_when_google_token_revoked_since_enqueue(self, fake_redis):
        from app.jobs import tasks

        user = _user(googleAccessToken=None)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = user

        with patch.object(tasks, "_redis", return_value=fake_redis), \
             patch.object(tasks, "get_db", return_value=db), \
             patch.object(tasks, "scan_emails_for_user") as scan:
            result = tasks.scan_user(str(user.id))

        scan.assert_not_called()
        assert result == {"user_id": str(user.id), "skipped": True, "reason": "no_google_token"}
        assert f"togi:lock:scan:{user.id}" not in fake_redis.store

    def test_lock_ttl_matches_task_time_limit(self):
        from app.jobs import tasks

        assert tasks.scan_user.time_limit == tasks._SCAN_LOCK_EXPIRY_SECONDS
        assert tasks.scan_user.soft_time_limit < tasks.scan_user.time_limit
