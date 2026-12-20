"""Foreign keys supplied in a request body must belong to the caller, and joins must not
borrow another user's rows (security audit leads 7, 8, 9)."""
import pytest

from app.models import Account, Context
from tests.factories import auth_headers, make_context, make_email_processed, make_task, make_user


@pytest.fixture()
def two_users(db_session):
    a = make_user(db_session)
    b = make_user(db_session)
    db_session.commit()
    return a, b


def test_task_list_does_not_join_other_users_email(client, db_session, two_users):
    a, b = two_users
    email = make_email_processed(db_session, b, email_id="victim-msg-1", subject="B secret subject")
    db_session.commit()
    r = client.post("/api/tasks/", headers=auth_headers(a), json={"title": "t", "sourceId": email.emailId})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    listed = [t for t in client.get("/api/tasks/", headers=auth_headers(a)).json() if t["id"] == tid][0]
    detail = client.get(f"/api/tasks/{tid}", headers=auth_headers(a)).json()
    for body in (listed, detail):
        assert body.get("sourceSubject") is None
        assert body.get("sourceSender") is None
        assert body.get("sourceThreadId") is None


def test_task_own_email_still_joins(client, db_session, two_users):
    a, _ = two_users
    email = make_email_processed(db_session, a, email_id="own-msg-1", subject="Mine")
    db_session.commit()
    tid = client.post("/api/tasks/", headers=auth_headers(a), json={"title": "t", "sourceId": email.emailId}).json()["id"]
    assert client.get(f"/api/tasks/{tid}", headers=auth_headers(a)).json()["sourceSubject"] == "Mine"


def test_task_parent_must_be_own(client, db_session, two_users):
    a, b = two_users
    foreign = make_task(db_session, b)
    own = make_task(db_session, a)
    db_session.commit()
    r = client.post("/api/tasks/", headers=auth_headers(a), json={"title": "t", "parentId": str(foreign.id)})
    assert r.status_code == 404
    r = client.patch(f"/api/tasks/{own.id}", headers=auth_headers(a), json={"parentId": str(foreign.id)})
    assert r.status_code == 404
    db_session.refresh(own)
    assert own.parentId is None


def test_context_create_rejects_foreign_account_and_parent(client, db_session, two_users):
    a, b = two_users
    acct = Account(userId=b.id, name="B-Account")
    db_session.add(acct)
    b_ctx = make_context(db_session, b)
    db_session.commit()
    r = client.post("/api/contexts/", headers=auth_headers(a), json={"type": "deal", "name": "x", "accountId": str(acct.id)})
    assert r.status_code == 404
    r = client.post("/api/contexts/", headers=auth_headers(a), json={"type": "deal", "name": "x", "parentContextId": str(b_ctx.id)})
    assert r.status_code == 404
    assert db_session.query(Context).filter(Context.userId == a.id).count() == 0


def test_context_create_accepts_own_account(client, db_session, two_users):
    a, _ = two_users
    acct = Account(userId=a.id, name="A-Account")
    db_session.add(acct)
    db_session.commit()
    r = client.post("/api/contexts/", headers=auth_headers(a), json={"type": "deal", "name": "x", "accountId": str(acct.id)})
    assert r.status_code == 201, r.text


def test_commitment_create_rejects_foreign_context(client, db_session, two_users):
    a, b = two_users
    b_ctx = make_context(db_session, b)
    db_session.commit()
    r = client.post("/api/commitments/", headers=auth_headers(a),
                    json={"description": "x", "owner": "o", "primaryContextId": str(b_ctx.id)})
    assert r.status_code == 404


def test_account_contexts_lists_only_own(client, db_session, two_users):
    """Reverse path: a context another user planted under my account id stays invisible."""
    a, b = two_users
    acct = Account(userId=a.id, name="A-Account")
    db_session.add(acct)
    db_session.flush()
    db_session.add(Context(userId=b.id, type="deal", name="planted", accountId=acct.id))
    db_session.commit()
    names = [c["name"] for c in client.get(f"/api/accounts/{acct.id}/contexts", headers=auth_headers(a)).json()]
    assert "planted" not in names

