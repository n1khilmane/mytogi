"""GET /api/gmail/thread-context — the rollout-05 combined sidebar endpoint.

One round-trip returning exactly what the extension's 4 thread-open GETs +
pending-actions return; each section must stay payload-identical to its
standalone endpoint (they share the payload functions, pinned here so a future
edit to one path can't silently diverge the other).
"""
import pytest


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)

MESSAGE_ID = "aa11bb22cc33dd44"
THREAD_ID = "ee55ff66aa77bb88"


def _seed_thread(db_session, test_user):
    from datetime import datetime, timedelta, timezone

    from app.models import CommitmentStatus, OutputClass
    from tests.factories import make_commitment

    now = datetime.now(timezone.utc)
    # Completed user commitment: ungates the thread's WOOs + fills the
    # auto-completed bucket of pending-actions.
    make_commitment(
        db_session, test_user, title="Recap sent",
        status=CommitmentStatus.completed, sourceId=MESSAGE_ID, sourceThreadId=THREAD_ID,
        closureChannel="outbound_match", completedAt=now - timedelta(minutes=5),
    )
    # Open detected user commitment on the message.
    make_commitment(
        db_session, test_user, title="Send pricing",
        sourceId=MESSAGE_ID, sourceThreadId=THREAD_ID,
    )
    # Detected counterparty WOO in the thread.
    make_commitment(
        db_session, test_user, title="Waiting on contract",
        output_class=OutputClass.counterparty_commitment,
        sourceId=MESSAGE_ID, sourceThreadId=THREAD_ID,
    )
    db_session.commit()


class TestThreadContext:
    def test_sections_match_standalone_endpoints(self, client, db_session, test_user):
        from tests.factories import auth_headers

        _seed_thread(db_session, test_user)
        headers = auth_headers(test_user)
        qs = f"messageId={MESSAGE_ID}&threadId={THREAD_ID}"

        combined = client.get(f"/api/gmail/thread-context?{qs}", headers=headers)
        assert combined.status_code == 200
        body = combined.json()
        # `detection` rides along since rollout 06 (ENABLE_DETECTION_STATUS on by default).
        assert set(body) == {
            "commitments", "completionPrompts", "pendingClosures",
            "pendingFollowupDrafts", "pendingActions", "generatedAt", "detection",
        }

        standalone = {
            "commitments": client.get(
                f"/api/gmail/contextual-commitments?{qs}&includeCounterparty=true", headers=headers
            ),
            "completionPrompts": client.get(
                f"/api/gmail/completion-prompts?{qs}", headers=headers
            ),
            "pendingClosures": client.get(
                f"/api/counterparty-closure/pending?thread_id={THREAD_ID}", headers=headers
            ),
            "pendingFollowupDrafts": client.get(
                f"/api/counterparty-followup/pending-drafts?thread_id={THREAD_ID}", headers=headers
            ),
            "pendingActions": client.get("/api/gmail/pending-actions", headers=headers),
        }
        for section, resp in standalone.items():
            assert resp.status_code == 200, section
            assert body[section] == resp.json(), f"{section} diverged from its standalone endpoint"

    def test_seeded_content_present(self, client, db_session, test_user):
        from tests.factories import auth_headers

        _seed_thread(db_session, test_user)
        body = client.get(
            f"/api/gmail/thread-context?messageId={MESSAGE_ID}&threadId={THREAD_ID}",
            headers=auth_headers(test_user),
        ).json()

        titles = {c["title"] for c in body["commitments"]}
        assert "Send pricing" in titles
        assert "Waiting on contract" in titles  # WOO ungated by the completed commitment
        feed_woos = [
            w["title"] for t in body["pendingActions"]["threads"] for w in t["openWOOs"]
        ]
        assert "Waiting on contract" in feed_woos

    def test_requires_auth(self, client):
        resp = client.get("/api/gmail/thread-context?messageId=abc123")
        assert resp.status_code in (401, 403)
