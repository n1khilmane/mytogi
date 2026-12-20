"""SEC-11: internal access to customer content.

Customers who have not opted in to prompt capture are invisible to the team dashboard,
replay and attachments; list views mask emails and drop bodies; an explicit open writes
an access_log row."""
from unittest.mock import patch
from uuid import uuid4

from app.config import settings
from app.models import AccessLog, FeedbackAttachment, FeedbackType, SuggestionFeedback
from app.services.feedback_access import mask_email, redact_emails
from tests.factories import (
    auth_headers,
    make_email_processed,
    make_model_invocation,
    make_user,
)


def _ticket(db, owner, **kw):
    fb = SuggestionFeedback(userId=owner.id, feedbackType=FeedbackType.dismiss,
                            reasonCategory=f"r{uuid4().hex[:6]}", body="secret body for jane@acme.com",
                            reasonText="mail from jane@acme.com", **kw)
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return fb


def _customer(db, opted_in=False):
    c = make_user(db, email=f"cust-{uuid4().hex[:6]}@customer.com", promptCaptureOptIn=opted_in)
    db.commit()
    return c


def test_mask_helpers():
    assert mask_email("jane.doe@acme.com") == "j***@acme.com"
    assert redact_emails("hi jane@acme.com and bob@x.io") == "hi j***@acme.com and b***@x.io"
    assert redact_emails(None) is None


def test_dashboard_excludes_customers_not_opted_in(client, db_session, test_user):
    out = _customer(db_session, opted_in=False)
    opted = _customer(db_session, opted_in=True)
    hidden, shown = _ticket(db_session, out), _ticket(db_session, opted)
    r = client.get("/api/feedback/dashboard", headers=auth_headers(test_user))
    ids = {row["id"] for row in r.json()["rows"]}
    assert str(shown.id) in ids and str(hidden.id) not in ids
    assert r.json()["total"] == len(ids)


def test_stats_and_users_exclude_customers_not_opted_in(client, db_session, test_user):
    out = _customer(db_session, opted_in=False)
    _ticket(db_session, out)
    stats = client.get("/api/feedback/dashboard/stats", headers=auth_headers(test_user)).json()
    assert stats["total"] == 0
    users = client.get("/api/feedback/dashboard/users", headers=auth_headers(test_user)).json()
    assert str(out.id) not in {u["id"] for u in users}


def test_team_member_not_opted_in_still_visible(client, db_session, test_user):
    member = make_user(db_session, email="lead@togi.ai", promptCaptureOptIn=False)
    db_session.commit()
    settings.FEEDBACK_TEAM_USER_IDS = f"{test_user.id},{member.id}"
    fb = _ticket(db_session, member)
    ids = {r["id"] for r in client.get("/api/feedback/dashboard", headers=auth_headers(test_user)).json()["rows"]}
    assert str(fb.id) in ids


def test_list_view_redacts_emails_and_bodies(client, db_session, test_user):
    owner = _customer(db_session, opted_in=True)
    email = make_email_processed(db_session, owner)
    email.from_ = "jane@acme.com"
    fb = _ticket(db_session, owner, emailProcessedId=email.id,
                 originalSuggestion={"title": "x"}, editDiff={"title": {"before": "a", "after": "b"}})
    row = next(r for r in client.get("/api/feedback/dashboard", headers=auth_headers(test_user)).json()["rows"]
               if r["id"] == str(fb.id))
    assert row["redacted"] is True
    assert row["userEmail"] == mask_email(owner.email) and "@customer.com" in row["userEmail"]
    assert row["userEmail"] != owner.email
    assert row["body"] is None and row["originalSuggestion"] is None
    assert row["editDiff"] == {"title": {}}
    assert row["email"]["from"] == "j***@acme.com"
    assert "jane@acme.com" not in (row["reasonText"] or "")
    assert db_session.query(AccessLog).count() == 0  # listing is not an open


def test_open_returns_full_content_and_writes_access_log(client, db_session, test_user):
    owner = _customer(db_session, opted_in=True)
    fb = _ticket(db_session, owner)
    r = client.get(f"/api/feedback/dashboard/{fb.id}", headers=auth_headers(test_user))
    assert r.status_code == 200
    assert r.json()["body"] == "secret body for jane@acme.com"
    assert r.json()["userEmail"] == owner.email
    assert r.json()["redacted"] is False
    log = db_session.query(AccessLog).one()
    assert (log.actorUserId, log.subjectUserId, log.resourceId) == (test_user.id, owner.id, fb.id)
    assert log.endpoint == "GET /api/feedback/dashboard/{id}" and log.createdAt is not None


def test_open_of_non_opted_in_customer_is_404_and_not_logged(client, db_session, test_user):
    fb = _ticket(db_session, _customer(db_session, opted_in=False))
    assert client.get(f"/api/feedback/dashboard/{fb.id}", headers=auth_headers(test_user)).status_code == 404
    assert db_session.query(AccessLog).count() == 0


def test_open_requires_team(client, db_session, test_user):
    fb = _ticket(db_session, _customer(db_session, opted_in=True))
    settings.FEEDBACK_TEAM_USER_IDS = str(uuid4())
    assert client.get(f"/api/feedback/dashboard/{fb.id}", headers=auth_headers(test_user)).status_code == 403


def test_attachments_gated_and_download_logged(client, db_session, test_user, tmp_path, monkeypatch):
    from app.services import feedback_uploads
    monkeypatch.setattr(settings, "FEEDBACK_UPLOAD_DIR", str(tmp_path))
    hidden = _ticket(db_session, _customer(db_session, opted_in=False))
    assert client.get(f"/api/feedback/{hidden.id}/attachments", headers=auth_headers(test_user)).status_code == 404

    owner = _customer(db_session, opted_in=True)
    fb = _ticket(db_session, owner)
    key = f"{fb.id}/a.png"
    feedback_uploads.path_for(key).parent.mkdir(parents=True, exist_ok=True)
    feedback_uploads.path_for(key).write_bytes(b"png")
    att = FeedbackAttachment(feedbackId=fb.id, kind="image", filename="a.png", mimeType="image/png",
                             sizeBytes=3, storageKey=key, uploadedBy=test_user.id)
    db_session.add(att)
    db_session.commit()
    assert client.get(f"/api/feedback/{fb.id}/attachments", headers=auth_headers(test_user)).status_code == 200
    assert client.get(f"/api/feedback/attachments/{att.id}", headers=auth_headers(test_user)).status_code == 200
    log = db_session.query(AccessLog).one()
    assert log.resourceType == "attachment" and log.subjectUserId == owner.id

    # a download for a hidden customer's attachment is 404
    hid_att = FeedbackAttachment(feedbackId=hidden.id, kind="image", filename="b.png", mimeType="image/png",
                                 sizeBytes=3, storageKey=f"{hidden.id}/b.png", uploadedBy=test_user.id)
    db_session.add(hid_att)
    db_session.commit()
    assert client.get(f"/api/feedback/attachments/{hid_att.id}", headers=auth_headers(test_user)).status_code == 404


def test_replay_gated_and_logged(client, db_session, test_user):
    hidden_owner = _customer(db_session, opted_in=False)
    hidden = _ticket(db_session, hidden_owner)
    for path, method in ((f"/api/feedback/{hidden.id}/replays", "get"),
                         (f"/api/feedback/{hidden.id}/replay-orgchart", "post")):
        assert getattr(client, method)(path, headers=auth_headers(test_user)).status_code == 404
    assert client.post(f"/api/feedback/{hidden.id}/replay", json={"model": "gemini-2.5-flash"},
                       headers=auth_headers(test_user)).status_code in (400, 404)

    owner = _customer(db_session, opted_in=True)
    email = make_email_processed(db_session, owner)
    fb = _ticket(db_session, owner, emailProcessedId=email.id)
    make_model_invocation(db_session, owner, emailProcessedId=email.id)
    db_session.commit()
    with patch("app.routes.feedback._generate"):
        r = client.get(f"/api/feedback/{fb.id}/replays", headers=auth_headers(test_user))
    assert r.status_code == 200
    log = db_session.query(AccessLog).one()
    assert log.endpoint == "GET /api/feedback/{id}/replays" and log.subjectUserId == owner.id


def test_replay_ignores_invocation_without_prompt(client, db_session, test_user):
    owner = _customer(db_session, opted_in=True)
    email = make_email_processed(db_session, owner)
    fb = _ticket(db_session, owner, emailProcessedId=email.id)
    make_model_invocation(db_session, owner, prompt_text=None, response_text=None, emailProcessedId=email.id)
    db_session.commit()
    r = client.get(f"/api/feedback/{fb.id}/replays", headers=auth_headers(test_user))
    assert r.status_code == 200 and r.json()["parentInvocationId"] is None


def test_ticket_subroutes_hide_non_opted_in_customers(client, db_session, test_user):
    hidden = _ticket(db_session, _customer(db_session, opted_in=False))
    h = auth_headers(test_user)
    base = f"/api/feedback/{hidden.id}"
    assert client.get(f"{base}/cases", headers=h).status_code == 404
    assert client.get(f"{base}/comments", headers=h).status_code == 404
    assert client.get(f"{base}/events", headers=h).status_code == 404
    assert client.post(f"{base}/comments", headers=h, json={"body": "x"}).status_code == 404
    assert client.patch(base, headers=h, json={"title": "x"}).status_code == 404
    assert client.patch(f"{base}/status", headers=h, json={"devStatus": "discuss"}).status_code == 404
    assert client.post(f"{base}/move-case", headers=h, json={"targetTicketId": None}).status_code == 404
