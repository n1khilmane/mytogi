"""GET /api/commitments/display-index — UI v4 Waiting-on-others index (card shape, all classes)."""
from datetime import datetime, timedelta, timezone

import pytest


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, n) for n in ("client", "db_session", "test_user"))


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


def test_index_returns_task_ids_project_and_people_for_all_classes(client, db_session, test_user):
    from app.models import CommitmentStatus, OutputClass, TaskStatus
    from tests.factories import auth_headers, make_commitment, make_context, make_task

    ctx = make_context(db_session, test_user, name="Fram Lab")
    mine = make_commitment(db_session, test_user, context=ctx, status=CommitmentStatus.pending, title="Send quote")
    # the linked Task is the display source of truth for the title once it exists
    mine_task = make_task(db_session, test_user, commitment=mine, title="Send quote", status=TaskStatus.needs_attention)
    woo = make_commitment(
        db_session, test_user, context=ctx, status=CommitmentStatus.pending, title="Signed order form",
        output_class=OutputClass.counterparty_commitment,
        counterpartyName="Dr. Meier", counterpartyEmailOrDomain="meier@fram-lab.example",
    )
    woo_task = make_task(db_session, test_user, commitment=woo, title="Signed order form", status=TaskStatus.pending)
    make_commitment(db_session, test_user, status=CommitmentStatus.completed, title="Done already",
                    completedAt=datetime.now(timezone.utc))
    make_commitment(db_session, test_user, status=CommitmentStatus.pending, title="Snoozed",
                    snoozedUntil=datetime.now(timezone.utc) + timedelta(days=1))
    db_session.commit()

    r = client.get("/api/commitments/display-index", headers=auth_headers(test_user))
    assert r.status_code == 200, r.text
    rows = {row["title"]: row for row in r.json()}
    assert set(rows) == {"Send quote", "Signed order form"}
    assert rows["Send quote"]["taskId"] == str(mine_task.id)
    assert rows["Send quote"]["contextName"] == "Fram Lab"
    assert rows["Send quote"]["holder"]["isMe"] is True
    assert rows["Signed order form"]["taskId"] == str(woo_task.id)
    assert rows["Signed order form"]["outputClass"] == "counterparty_commitment"
    assert rows["Signed order form"]["holder"] == {"name": "Dr. Meier", "email": "meier@fram-lab.example", "isMe": False}
    assert rows["Signed order form"]["counterpartyName"] == "Dr. Meier"


def test_index_is_user_scoped(client, db_session, test_user):
    from app.models import CommitmentStatus
    from tests.factories import auth_headers, make_commitment, make_user

    other = make_user(db_session, email="other@example.com")
    make_commitment(db_session, other, status=CommitmentStatus.pending, title="Not yours")
    db_session.commit()
    r = client.get("/api/commitments/display-index", headers=auth_headers(test_user))
    assert r.status_code == 200
    assert all(row["title"] != "Not yours" for row in r.json())
