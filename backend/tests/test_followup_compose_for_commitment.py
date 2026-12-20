"""POST /api/counterparty-followup/commitments/{id}/compose — UI v4 Waiting-on-others Send."""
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

URL = "/api/counterparty-followup/commitments/{}/compose"


@pytest.fixture()
def fake_gmail(monkeypatch):
    calls = []

    async def fake_create(db, *, user, draft, cc=None):
        calls.append(draft)
        return "gmail-draft-1"

    monkeypatch.setattr("app.routes.counterparty_followup.create_followup_gmail_draft", fake_create)
    return calls


def _dep(db_session, user, **kw):
    from app.models import CommitmentStatus, OutputClass
    from tests.factories import make_commitment

    return make_commitment(
        db_session, user, output_class=OutputClass.counterparty_commitment,
        status=CommitmentStatus.pending, title="Send the signed order form", **kw,
    )


def test_creates_draft_in_thread(client, db_session, test_user, fake_gmail):
    from app.models import FollowupDraft, FollowupDraftStatus
    from tests.factories import auth_headers

    c = _dep(db_session, test_user, sourceThreadId="thr1", counterpartyEmailOrDomain="jane@acme.com")
    db_session.commit()
    r = client.post(URL.format(c.id), json={"body": "Hi Jane — quick check?"}, headers=auth_headers(test_user))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gmail_draft_id"] == "gmail-draft-1"
    assert body["gmail_url"].endswith("#all/thr1")
    d = db_session.query(FollowupDraft).filter(FollowupDraft.leadCommitmentId == c.id).one()
    assert d.status == FollowupDraftStatus.awaiting_mark_sent
    assert d.body == "Hi Jane — quick check?"
    assert len(fake_gmail) == 1


def test_reuses_active_togi_draft(client, db_session, test_user, fake_gmail):
    from app.models import FollowupDraft, FollowupDraftStatus
    from tests.factories import auth_headers

    c = _dep(db_session, test_user, sourceThreadId="thr2", counterpartyEmailOrDomain="jane@acme.com")
    existing = FollowupDraft(
        userId=test_user.id, leadCommitmentId=c.id, dependencyIds=[str(c.id)], threadId="thr2",
        status=FollowupDraftStatus.ready, body="Togi text", subject="Order form",
    )
    db_session.add(existing)
    db_session.commit()
    r = client.post(URL.format(c.id), json={"body": "My text"}, headers=auth_headers(test_user))
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(existing.id)
    db_session.refresh(existing)
    assert existing.body == "My text" and existing.edited
    assert db_session.query(FollowupDraft).filter(FollowupDraft.leadCommitmentId == c.id).count() == 1


@pytest.mark.parametrize("payload,detail", [
    ({"body": "   "}, "empty"),
    ({"body": "hi", "mode": "send"}, "not supported"),
])
def test_rejects_bad_payload(client, db_session, test_user, fake_gmail, payload, detail):
    from tests.factories import auth_headers

    c = _dep(db_session, test_user, sourceThreadId="thr3")
    db_session.commit()
    r = client.post(URL.format(c.id), json=payload, headers=auth_headers(test_user))
    assert r.status_code == 400
    assert detail in r.json()["detail"]
    assert not fake_gmail


def test_no_thread_and_no_email_is_400(client, db_session, test_user, fake_gmail):
    from tests.factories import auth_headers

    c = _dep(db_session, test_user, counterpartyEmailOrDomain="acme.com")
    db_session.commit()
    r = client.post(URL.format(c.id), json={"body": "hi"}, headers=auth_headers(test_user))
    assert r.status_code == 400
    assert "email" in r.json()["detail"]


def test_other_users_commitment_is_404(client, db_session, test_user, fake_gmail):
    from tests.factories import auth_headers, make_user

    other = make_user(db_session)
    c = _dep(db_session, other, sourceThreadId="thr4")
    db_session.commit()
    r = client.post(URL.format(c.id), json={"body": "hi"}, headers=auth_headers(test_user))
    assert r.status_code == 404


def test_extra_holders_are_cc(client, db_session, test_user, monkeypatch):
    """UI v4 multi-holder: the other people on the item are Cc'd; the primary and the user are not."""
    from app.models import OutputClass
    from tests.factories import auth_headers, make_commitment

    seen = {}

    async def fake_create(db, *, user, draft, cc=None):
        seen["cc"] = cc
        return "gd-cc"

    monkeypatch.setattr("app.routes.counterparty_followup.create_followup_gmail_draft", fake_create)
    c = make_commitment(
        db_session, test_user, output_class=OutputClass.counterparty_commitment,
        counterpartyName="Tara", counterpartyEmailOrDomain="tara@partner.example", sourceThreadId="thr-cc",
        extraHolders=[
            {"name": "Catherine", "email": "catherine@partner.example"},
            {"name": "Tara again", "email": "TARA@partner.example"},
            {"name": "No mail", "email": None},
        ],
    )
    db_session.commit()
    resp = client.post(f"/api/counterparty-followup/commitments/{c.id}/compose", headers=auth_headers(test_user),
                       json={"body": "Any news on the attendance list?", "mode": "draft"})
    assert resp.status_code == 200, resp.text
    assert seen["cc"] == ["catherine@partner.example"]
