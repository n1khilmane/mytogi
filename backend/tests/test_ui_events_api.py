"""POST /api/telemetry/ui-events — UI v4 button-usage events."""
import pytest


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
        return all(hasattr(conftest, n) for n in ("client", "db_session", "test_user"))
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


def test_stores_valid_events_and_skips_bad_names(client, db_session, test_user):
    from app.models import ExecutionTelemetry
    from tests.factories import auth_headers

    r = client.post(
        "/api/telemetry/ui-events",
        json={"events": [
            {"name": "v4.sort.move_all_top", "props": {"n": 3}, "at": "2026-10-16T10:00:00Z"},
            {"name": "Bad Name!", "props": {}},
        ]},
        headers=auth_headers(test_user),
    )
    assert r.status_code == 200
    assert r.json() == {"stored": 1}
    rows = db_session.query(ExecutionTelemetry).filter(ExecutionTelemetry.userId == test_user.id).all()
    assert [x.action for x in rows] == ["ui:v4.sort.move_all_top"]
    assert rows[0].telemetry_metadata == {"n": 3, "at": "2026-10-16T10:00:00Z"}


def test_rejects_oversized_batch(client, test_user):
    from tests.factories import auth_headers

    r = client.post(
        "/api/telemetry/ui-events",
        json={"events": [{"name": "x"}] * 51},
        headers=auth_headers(test_user),
    )
    assert r.status_code == 422
