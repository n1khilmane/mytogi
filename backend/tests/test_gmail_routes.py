"""Tests for Gmail API routes (contextual-commitments, pending-actions).

The legacy AISuggestion surface (/contextual-suggestions, /api/suggestions/*)
is permanently 410 Gone after the commitment-architecture cutover — pinned here
so it can never silently come back to life.
"""
from datetime import datetime, timezone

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


class TestLegacyEndpointsGone:
    """The retired AISuggestion pipeline must answer 410, not resurrect."""

    def test_contextual_suggestions_returns_410(self, client, test_user):
        from tests.factories import auth_headers

        response = client.get(
            "/api/gmail/contextual-suggestions?messageId=abc123",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 410
        assert "contextual-commitments" in response.json()["detail"]


class TestContextualCommitments:
    """GET /api/gmail/contextual-commitments — the current sidebar feed."""

    def _commitment(self, db_session, test_user, *, source_id, **overrides):
        from tests.factories import make_commitment

        return make_commitment(
            db_session, test_user, sourceId=source_id, sourceType="email", **overrides
        )

    def test_returns_detected_commitments_for_message(self, client, db_session, test_user):
        from tests.factories import auth_headers

        message_id = "abc123f"
        self._commitment(db_session, test_user, source_id=message_id, title="For this email")
        self._commitment(db_session, test_user, source_id="fff9999", title="Other email")
        db_session.commit()

        response = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        titles = [row["title"] for row in response.json()]
        assert "For this email" in titles
        assert "Other email" not in titles

    def test_dismissed_commitments_are_filtered(self, client, db_session, test_user):
        from tests.factories import auth_headers

        message_id = "abc4567"
        self._commitment(
            db_session, test_user, source_id=message_id, title="Dismissed",
            dismissedAt=datetime.now(timezone.utc),
        )
        db_session.commit()

        response = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert response.json() == []

    def test_requires_authentication(self, client):
        response = client.get("/api/gmail/contextual-commitments?messageId=abc123")
        assert response.status_code in (401, 403)

    def test_outbound_delegation_woo_visible_without_completed_commitment(self, client, db_session, test_user, monkeypatch):
        """A WOO detected from the user's OWN sent email (sourceSender = the user) shows as
        soon as it exists — sending the delegation IS the user's part, so the "finish your
        part first" gate does not apply. Match is case-insensitive."""
        from app.config import settings
        from app.models import OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_COMPOSITION_V22", True)  # the gate lives in the v2.2 branch

        message_id = "abc7770"
        self._commitment(
            db_session, test_user, source_id=message_id, title="Waiting on Bob for the spec",
            output_class=OutputClass.counterparty_commitment,
            sourceSender=test_user.email.upper(), counterpartyName="Bob",
        )
        db_session.commit()

        response = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}&includeCounterparty=true",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert [r["title"] for r in response.json()] == ["Waiting on Bob for the spec"]

    def test_woo_on_user_started_thread_resolves_through_the_message(self, client, db_session, test_user, monkeypatch):
        """Gmail hands 'thread-a:r<n>' for a thread the user started; it cannot be converted to
        the hex thread id the scan stored, so the sidebar resolves the thread via the message.
        The real extension always sends threadId, which is how this hid outbound WOOs in prod."""
        from app.config import settings
        from app.models import EmailProcessed, OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_COMPOSITION_V22", True)

        message_id, thread_id = "1a0bf8dd938878d7", "1a0bf8d58fe7a554"
        db_session.add(EmailProcessed(
            userId=test_user.id, emailId=message_id, threadId=thread_id,
            subject="Proposal for your review", from_=test_user.email, kind="sent",
        ))
        self._commitment(
            db_session, test_user, source_id=message_id, title="Waiting on Maya for the review",
            output_class=OutputClass.counterparty_commitment, sourceThreadId=thread_id,
            sourceSender=test_user.email, counterpartyName="Maya",
        )
        db_session.commit()

        for path in ("contextual-commitments", "thread-context"):
            response = client.get(
                f"/api/gmail/{path}?messageId={message_id}"
                "&threadId=thread-a%3Ar7108536163278271687&includeCounterparty=true",
                headers=auth_headers(test_user),
            )
            assert response.status_code == 200
            body = response.json()
            rows = body["commitments"] if path == "thread-context" else body
            assert [r["title"] for r in rows] == ["Waiting on Maya for the review"], path

    def test_gate_hidden_woo_stays_off_the_sidebar(self, client, db_session, test_user, monkeypatch):
        """A row a gate hid (suppressedByGate: Gate C "ownership" / Gate B "dependency") never
        surfaces — not even through the outbound bypass. It lives on the suppressed-WOO review
        list until restored."""
        from app.config import settings
        from app.models import OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_COMPOSITION_V22", True)

        message_id = "abc7771"
        self._commitment(
            db_session, test_user, source_id=message_id, title="Hidden by ownership",
            output_class=OutputClass.counterparty_commitment,
            sourceSender=test_user.email, counterpartyName="Bob",
            suppressedByGate="ownership", relevanceTier="low_relevance",
        )
        self._commitment(
            db_session, test_user, source_id=message_id, title="Visible",
            output_class=OutputClass.counterparty_commitment,
            sourceSender=test_user.email, counterpartyName="Carol",
        )
        db_session.commit()

        response = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}&includeCounterparty=true",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert [r["title"] for r in response.json()] == ["Visible"]

    def test_outbound_delegation_woo_from_alias_is_visible(self, client, db_session, test_user, monkeypatch):
        """A WOO sent from one of the user's send-as aliases is still the user's own mail."""
        from app.config import settings
        from app.models import OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_COMPOSITION_V22", True)
        test_user.emailAliases = ["sales-alias@example.org"]
        db_session.commit()
        message_id = "abc7772"
        self._commitment(
            db_session, test_user, source_id=message_id, title="Waiting on Bob (alias send)",
            output_class=OutputClass.counterparty_commitment,
            sourceSender="sales-alias@example.org", counterpartyName="Bob",
        )
        db_session.commit()

        response = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}&includeCounterparty=true",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert [r["title"] for r in response.json()] == ["Waiting on Bob (alias send)"]

    def test_inbound_detected_woo_still_gated_behind_completed_commitment(self, client, db_session, test_user, monkeypatch):
        """Regression guard for the bypass above: an auto-detected WOO from an INBOUND
        email (sourceSender = the counterparty) stays hidden until the user completes
        their part in the thread."""
        from app.config import settings
        from app.models import OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_COMPOSITION_V22", True)

        message_id = "abc7771"
        self._commitment(
            db_session, test_user, source_id=message_id, title="Bob owes the spec",
            output_class=OutputClass.counterparty_commitment,
            sourceSender="bob@acme.com", counterpartyName="Bob",
        )
        db_session.commit()

        response = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}&includeCounterparty=true",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert response.json() == []


class TestPendingActions:
    """GET /api/gmail/pending-actions — the 'needs your attention' feed."""

    def test_woo_gated_on_completed_user_commitment_in_thread(self, client, db_session, test_user):
        from datetime import datetime, timezone

        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        # Thread T1: user commitment completed → its WOO must surface.
        make_commitment(
            db_session, test_user, title="Done deed", sourceThreadId="feed0t1",
            status=CommitmentStatus.completed, completedAt=datetime.now(timezone.utc),
        )
        make_commitment(
            db_session, test_user, title="Waiting on Priya", sourceThreadId="feed0t1",
            output_class=OutputClass.counterparty_commitment,
        )
        # Thread T2: WOO with no completed user commitment → gated out.
        make_commitment(
            db_session, test_user, title="Waiting on John", sourceThreadId="feed0t2",
            output_class=OutputClass.counterparty_commitment,
        )
        db_session.commit()

        response = client.get("/api/gmail/pending-actions", headers=auth_headers(test_user))
        assert response.status_code == 200
        woo_titles = [
            w["title"]
            for thread in response.json()["threads"]
            for w in thread["openWOOs"]
        ]
        assert "Waiting on Priya" in woo_titles
        assert "Waiting on John" not in woo_titles

    def test_auto_completed_only_within_undo_window(self, client, db_session, test_user):
        from datetime import datetime, timedelta, timezone

        from app.models import CommitmentStatus
        from tests.factories import auth_headers, make_commitment

        now = datetime.now(timezone.utc)
        make_commitment(
            db_session, test_user, title="Fresh auto-close", sourceThreadId="feed1t1",
            status=CommitmentStatus.completed, completedAt=now - timedelta(hours=1),
            closureChannel="outbound_match",
        )
        make_commitment(
            db_session, test_user, title="Stale auto-close", sourceThreadId="feed1t2",
            status=CommitmentStatus.completed, completedAt=now - timedelta(hours=30),
            closureChannel="outbound_match",
        )
        db_session.commit()

        response = client.get("/api/gmail/pending-actions", headers=auth_headers(test_user))
        assert response.status_code == 200
        auto_titles = [
            a["title"]
            for thread in response.json()["threads"]
            for a in thread["autoCompleted"]
        ]
        assert "Fresh auto-close" in auto_titles
        assert "Stale auto-close" not in auto_titles

    def test_due_reminder_surfaces(self, client, db_session, test_user):
        from datetime import datetime, timedelta, timezone

        from tests.factories import auth_headers, make_commitment

        make_commitment(
            db_session, test_user, title="Nudge me", sourceThreadId="feed2t1",
            reminderDate=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        db_session.commit()

        response = client.get("/api/gmail/pending-actions", headers=auth_headers(test_user))
        assert response.status_code == 200
        reminder_titles = [
            r["title"]
            for thread in response.json()["threads"]
            for r in thread["reminders"]
        ]
        assert "Nudge me" in reminder_titles

    def test_requires_authentication(self, client):
        assert client.get("/api/gmail/pending-actions").status_code in (401, 403)


class TestIntegration:
    """Full extension flow: auth → fetch commitments → accept → task exists."""

    def test_full_extension_flow(self, client, db_session, test_user):
        from app.models import Task
        from tests.factories import auth_headers, make_commitment

        headers = auth_headers(test_user)

        message_id = "beef012"
        commitment = make_commitment(
            db_session, test_user, sourceId=message_id, sourceType="email",
            title="Integration test commitment",
        )
        db_session.commit()

        fetch = client.get(
            f"/api/gmail/contextual-commitments?messageId={message_id}", headers=headers
        )
        assert fetch.status_code == 200
        assert [row["title"] for row in fetch.json()] == ["Integration test commitment"]

        accept = client.post(f"/api/commitments/{commitment.id}/accept", headers=headers, json={})
        assert accept.status_code == 200

        task = db_session.query(Task).filter(Task.commitmentId == commitment.id).one()
        assert task.title == "Integration test commitment"
