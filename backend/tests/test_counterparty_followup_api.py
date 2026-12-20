"""API tests for /api/counterparty-followup (Spec 5 — Follow-up Execution): draft review
(pending list, edit, mark-sent, reject), per-counterparty auto-draft preference, and the
staleness validation actions. Also covers POST /api/commitments/{id}/snooze-followup and
/unsnooze-followup (app/routes/commitments.py ~L185-242), which drive the same
nextFollowUpAt clock these drafts gate on.

Endpoints requiring a live Gmail draft/send or LLM draft generation (compose, regenerate,
generate) are intentionally NOT covered here — this suite makes no network/LLM calls.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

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


def _now():
    return datetime.now(timezone.utc)


def _make_draft(db, user, *, commitment=None, **overrides):
    from app.models import FollowupDraft, FollowupDraftStatus

    kwargs = dict(
        userId=user.id,
        counterpartyEmailOrDomain="counterparty@acme.com",
        threadId="thread-abc123",
        leadCommitmentId=commitment.id if commitment else None,
        dependencyIds=[str(commitment.id)] if commitment else [],
        status=FollowupDraftStatus.ready,
        toneLevel=0,
        subject="Checking in",
        body="Hi, just following up on this.",
    )
    kwargs.update(overrides)
    draft = FollowupDraft(**kwargs)
    db.add(draft)
    db.flush()
    return draft


class TestPendingDrafts:
    def test_returns_only_ready_and_awaiting(self, client, db_session, test_user):
        from app.models import FollowupDraftStatus
        from tests.factories import auth_headers

        ready = _make_draft(db_session, test_user, subject="Ready draft")
        awaiting = _make_draft(
            db_session, test_user, subject="Awaiting draft",
            status=FollowupDraftStatus.awaiting_mark_sent,
        )
        sent = _make_draft(db_session, test_user, subject="Sent draft", status=FollowupDraftStatus.sent)
        db_session.commit()

        response = client.get(
            "/api/counterparty-followup/pending-drafts", headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        ids = {d["id"] for d in response.json()["drafts"]}
        assert str(ready.id) in ids
        assert str(awaiting.id) in ids
        assert str(sent.id) not in ids

    def test_filters_by_thread_id(self, client, db_session, test_user):
        from tests.factories import auth_headers

        target = _make_draft(db_session, test_user, threadId="thread-target")
        _make_draft(db_session, test_user, threadId="thread-other")
        db_session.commit()

        response = client.get(
            "/api/counterparty-followup/pending-drafts?thread_id=thread-target",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        ids = {d["id"] for d in response.json()["drafts"]}
        assert ids == {str(target.id)}

    def test_requires_authentication(self, client):
        response = client.get("/api/counterparty-followup/pending-drafts")
        assert response.status_code in (401, 403)


class TestEditDraft:
    def test_edit_updates_subject_and_body(self, client, db_session, test_user):
        from tests.factories import auth_headers

        draft = _make_draft(db_session, test_user, subject="Old subject", body="Old body")
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/drafts/{draft.id}/edit",
            headers=auth_headers(test_user),
            json={"subject": "New subject", "body": "New body"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["subject"] == "New subject"
        assert body["edited"] is True

        db_session.refresh(draft)
        assert draft.subject == "New subject"
        assert draft.body == "New body"
        assert draft.edited is True
        assert draft.editDiff["subject"] == {"before": "Old subject", "after": "New subject"}

    def test_edit_rejected_once_sent(self, client, db_session, test_user):
        from app.models import FollowupDraftStatus
        from tests.factories import auth_headers

        draft = _make_draft(db_session, test_user, status=FollowupDraftStatus.sent)
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/drafts/{draft.id}/edit",
            headers=auth_headers(test_user), json={"subject": "Nope"},
        )
        assert response.status_code == 400

    def test_edit_not_found_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/counterparty-followup/drafts/{uuid4()}/edit",
            headers=auth_headers(test_user), json={"subject": "x"},
        )
        assert response.status_code == 404


class TestMarkSent:
    def test_mark_sent_seals_draft_and_resets_followup_clock(self, client, db_session, test_user):
        from app.models import CommitmentStatus, FollowupDraftStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected, counterpartyEmailOrDomain="counterparty@acme.com",
        )
        draft = _make_draft(db_session, test_user, commitment=dep)
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/drafts/{draft.id}/mark-sent", headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert response.json()["status"] == "sent"

        db_session.refresh(draft)
        db_session.refresh(dep)
        assert draft.status == FollowupDraftStatus.sent
        assert draft.sentAt is not None
        assert dep.priorFollowUpCount == 1
        assert dep.lastFollowUpSentAt is not None
        assert dep.nextFollowUpAt is not None and dep.nextFollowUpAt > _now()

    def test_mark_sent_not_found_404(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/counterparty-followup/drafts/{uuid4()}/mark-sent", headers=auth_headers(test_user),
        )
        assert response.status_code == 404


class TestReject:
    def test_reject_not_ready_applies_cooldown(self, client, db_session, test_user):
        from app.models import CommitmentStatus, FollowupDraftStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        draft = _make_draft(db_session, test_user, commitment=dep)
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/drafts/{draft.id}/reject",
            headers=auth_headers(test_user), json={"reason": "not_ready"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "rejected"

        db_session.refresh(draft)
        db_session.refresh(dep)
        assert draft.status == FollowupDraftStatus.rejected
        assert draft.rejectedReason == "not_ready"
        # default snooze is FOLLOWUP_SNOOZE_HOURS[0] == 24h when no snooze_hours given
        assert dep.nextFollowUpAt is not None
        assert dep.nextFollowUpAt > _now() + timedelta(hours=23)

    def test_reject_invalid_reason_400(self, client, db_session, test_user):
        from tests.factories import auth_headers

        draft = _make_draft(db_session, test_user)
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/drafts/{draft.id}/reject",
            headers=auth_headers(test_user), json={"reason": "not_a_real_reason"},
        )
        assert response.status_code == 400


class TestPreferences:
    def test_default_preference_is_yes_when_unset(self, client, test_user):
        from tests.factories import auth_headers

        response = client.get(
            "/api/counterparty-followup/preferences/counterparty@acme.com",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert response.json()["auto_draft"] == "yes"

    def test_put_then_get_roundtrip(self, client, db_session, test_user):
        from app.models import CounterpartyFollowupPreference, FollowupAutoDraft
        from tests.factories import auth_headers

        put = client.put(
            "/api/counterparty-followup/preferences/counterparty@acme.com",
            headers=auth_headers(test_user), json={"auto_draft": "no"},
        )
        assert put.status_code == 200
        assert put.json()["auto_draft"] == "no"

        row = db_session.query(CounterpartyFollowupPreference).filter(
            CounterpartyFollowupPreference.userId == test_user.id,
        ).one()
        assert row.autoDraft == FollowupAutoDraft.no

        get = client.get(
            "/api/counterparty-followup/preferences/counterparty@acme.com",
            headers=auth_headers(test_user),
        )
        assert get.json()["auto_draft"] == "no"

    def test_put_invalid_value_400(self, client, test_user):
        from tests.factories import auth_headers

        response = client.put(
            "/api/counterparty-followup/preferences/counterparty@acme.com",
            headers=auth_headers(test_user), json={"auto_draft": "maybe"},
        )
        assert response.status_code == 400


class TestStaleness:
    def test_confirm_resumes_pending_when_accepted(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.stale_pending_validation, acceptedAt=_now(),
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/deps/{dep.id}/staleness/confirm",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert response.json()["status"] == "pending"

        db_session.refresh(dep)
        assert dep.status == CommitmentStatus.pending
        assert dep.engagementResetAt is not None

    def test_dismiss_closes_dependency(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.stale_pending_validation,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/deps/{dep.id}/staleness/dismiss",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 200
        assert response.json()["status"] == "dismissed"

        db_session.refresh(dep)
        assert dep.status == CommitmentStatus.dismissed

    def test_invalid_action_400(self, client, test_user):
        from tests.factories import auth_headers

        response = client.post(
            f"/api/counterparty-followup/deps/{uuid4()}/staleness/bogus",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 400

    def test_wrong_status_400(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()

        response = client.post(
            f"/api/counterparty-followup/deps/{dep.id}/staleness/confirm",
            headers=auth_headers(test_user),
        )
        assert response.status_code == 400


class TestSnoozeFollowup:
    """POST /api/commitments/{id}/snooze-followup + /unsnooze-followup (app/routes/commitments.py)."""

    def test_snooze_sets_next_followup_and_leaves_snoozed_until_alone(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()
        until = _now() + timedelta(days=14)

        response = client.post(
            f"/api/commitments/{dep.id}/snooze-followup",
            headers=auth_headers(test_user), json={"until": until.isoformat()},
        )
        assert response.status_code == 200

        db_session.refresh(dep)
        assert dep.nextFollowUpAt is not None
        assert abs((dep.nextFollowUpAt - until).total_seconds()) < 2
        # snooze-followup must NOT touch the (separate) snoozedUntil field.
        assert dep.snoozedUntil is None

        unsnooze = client.post(
            f"/api/commitments/{dep.id}/unsnooze-followup", headers=auth_headers(test_user),
        )
        assert unsnooze.status_code == 200

        db_session.refresh(dep)
        # wake_followup resets the clock to "now" (immediately eligible), not None.
        assert dep.nextFollowUpAt <= _now() + timedelta(seconds=5)

    def test_snooze_requires_until(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            status=CommitmentStatus.detected,
        )
        db_session.commit()

        response = client.post(
            f"/api/commitments/{dep.id}/snooze-followup", headers=auth_headers(test_user), json={},
        )
        assert response.status_code == 400

    def test_snooze_rejects_non_counterparty_commitment(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment

        dep = make_commitment(db_session, test_user)  # default outputClass=user_commitment
        db_session.commit()

        response = client.post(
            f"/api/commitments/{dep.id}/snooze-followup",
            headers=auth_headers(test_user),
            json={"until": (_now() + timedelta(days=1)).isoformat()},
        )
        assert response.status_code == 400


def test_pending_drafts_hide_drafts_whose_lead_is_no_longer_current(client, db_session, test_user):
    """The sidebar "Draft ready" card comes from here: a closed (or escalated) lead must not show
    even before the seal sweep supersedes the draft."""
    from app.models import CommitmentStatus, FollowupDraft, FollowupDraftStatus, OutputClass
    from tests.factories import auth_headers, make_commitment

    c = make_commitment(db_session, test_user, output_class=OutputClass.counterparty_commitment,
                        status=CommitmentStatus.pending, counterpartyEmailOrDomain="nikolay@partner.example")
    d = FollowupDraft(userId=test_user.id, leadCommitmentId=c.id, dependencyIds=[str(c.id)],
                      counterpartyEmailOrDomain="nikolay@partner.example", status=FollowupDraftStatus.ready,
                      subject="Following up", body="Hi Nikolay, any news?")
    db_session.add(d)
    db_session.commit()
    h = auth_headers(test_user)

    ids = [x["id"] for x in client.get("/api/counterparty-followup/pending-drafts", headers=h).json()["drafts"]]
    assert str(d.id) in ids

    for closed in (CommitmentStatus.completed, CommitmentStatus.escalated, CommitmentStatus.dismissed):
        c.status = closed
        db_session.commit()
        ids = [x["id"] for x in client.get("/api/counterparty-followup/pending-drafts", headers=h).json()["drafts"]]
        assert str(d.id) not in ids, closed


def test_bundled_draft_follows_its_lead(client, db_session, test_user):
    """Lead closed, a bundled dep still open: hidden by the read rule AND superseded by the sweep
    (same rule), so the trigger can draft afresh for the open dep."""
    from app.models import CommitmentStatus, FollowupDraft, FollowupDraftStatus, OutputClass
    from app.services.followup.followup_service import reconcile_draft
    from tests.factories import auth_headers, make_commitment

    lead = make_commitment(db_session, test_user, output_class=OutputClass.counterparty_commitment,
                           status=CommitmentStatus.completed, counterpartyEmailOrDomain="nikolay@partner.example")
    other = make_commitment(db_session, test_user, output_class=OutputClass.counterparty_commitment,
                            status=CommitmentStatus.pending, counterpartyEmailOrDomain="nikolay@partner.example")
    d = FollowupDraft(userId=test_user.id, leadCommitmentId=lead.id, dependencyIds=[str(lead.id), str(other.id)],
                      counterpartyEmailOrDomain="nikolay@partner.example", status=FollowupDraftStatus.ready,
                      subject="Following up", body="Hi Nikolay, two things…")
    db_session.add(d)
    db_session.commit()
    ids = [x["id"] for x in client.get("/api/counterparty-followup/pending-drafts", headers=auth_headers(test_user)).json()["drafts"]]
    assert str(d.id) not in ids
    assert reconcile_draft(db_session, draft=d) == "superseded_closed"
    assert d.status == FollowupDraftStatus.superseded and d.supersededReason == "dependency_closed"
