"""Rollout 06 P6: the per-thread "detecting" marker behind ENABLE_DETECTION_STATUS,
`thread-context.detection` and `GET /api/gmail/detection-status`."""
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.config import settings
from app.services.gmail import detection_status as ds


class _FakeRedis:
    def __init__(self):
        self.store = {}
        self.ttl = {}

    def set(self, key, value, ex=None, nx=False):
        self.store[key] = value
        self.ttl[key] = ex
        return True

    def delete(self, key):
        self.store.pop(key, None)

    def exists(self, key):
        return 1 if key in self.store else 0


class TestMarker:
    def test_mark_clear_is_detecting(self, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", True)
        r = _FakeRedis()
        uid = uuid4()
        with patch.object(ds, "get_redis", return_value=r):
            assert ds.is_detecting(uid, "t1") is False
            ds.mark_detecting(uid, "t1")
            assert r.ttl[ds.detecting_key(uid, "t1")] == ds.DETECTING_TTL_SECONDS
            assert ds.is_detecting(uid, "t1") is True
            assert ds.is_detecting(uid, "other") is False
            ds.clear_detecting(uid, "t1")
            assert ds.is_detecting(uid, "t1") is False

    def test_flag_off_touches_nothing(self, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", False)
        r = _FakeRedis()
        with patch.object(ds, "get_redis", return_value=r):
            ds.mark_detecting(uuid4(), "t1")
            assert r.store == {}
            assert ds.is_detecting(uuid4(), "t1") is False

    def test_no_thread_is_noop(self, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", True)
        r = _FakeRedis()
        with patch.object(ds, "get_redis", return_value=r):
            ds.mark_detecting(uuid4(), None)
            assert r.store == {}

    def test_redis_failure_never_raises(self, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", True)

        def boom():
            raise ConnectionError("redis down")

        with patch.object(ds, "get_redis", side_effect=boom):
            ds.mark_detecting(uuid4(), "t1")
            ds.clear_detecting(uuid4(), "t1")
            assert ds.is_detecting(uuid4(), "t1") is False


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


pytestmark_db = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)

MESSAGE_ID = "aa11bb22cc33dd44"
THREAD_ID = "ee55ff66aa77bb88"


@pytestmark_db
class TestRoutes:
    def test_thread_context_omits_detection_while_off(self, client, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", False)
        body = client.get(f"/api/gmail/thread-context?messageId={MESSAGE_ID}&threadId={THREAD_ID}", headers=auth_headers(test_user)).json()
        assert "detection" not in body
        assert client.get(f"/api/gmail/detection-status?messageId={MESSAGE_ID}&threadId={THREAD_ID}", headers=auth_headers(test_user)).status_code == 404

    def test_running_and_idle(self, client, test_user, monkeypatch):
        from app.routes import gmail as gmail_routes
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", True)
        h = auth_headers(test_user)
        qs = f"messageId={MESSAGE_ID}&threadId={THREAD_ID}"
        with patch.object(gmail_routes, "is_detecting", return_value=True):
            assert client.get(f"/api/gmail/thread-context?{qs}", headers=h).json()["detection"] == {"status": "running"}
            assert client.get(f"/api/gmail/detection-status?{qs}", headers=h).json()["status"] == "running"
        with patch.object(gmail_routes, "is_detecting", return_value=False), \
             patch.object(gmail_routes, "_get_redetect_status", return_value=None):
            assert client.get(f"/api/gmail/thread-context?{qs}", headers=h).json()["detection"] == {"status": "idle"}
            assert client.get(f"/api/gmail/detection-status?{qs}", headers=h).json()["status"] == "idle"

    def test_redetect_pending_counts_as_running(self, client, test_user, monkeypatch):
        from app.routes import gmail as gmail_routes
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_DETECTION_STATUS", True)
        h = auth_headers(test_user)
        with patch.object(gmail_routes, "is_detecting", return_value=False), \
             patch.object(gmail_routes, "_get_redetect_status", return_value={"status": "pending"}):
            resp = client.get(f"/api/gmail/detection-status?messageId={MESSAGE_ID}&threadId={THREAD_ID}", headers=h)
            assert resp.json()["status"] == "running"
