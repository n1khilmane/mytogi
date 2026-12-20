"""Manual tickets, comments, activity log and attachments (feedback tracker PR 5)."""
from uuid import uuid4

import pytest

from app.config import settings
from app.models import FeedbackEvent, FeedbackType, SuggestionFeedback


def _h(user):
    from tests.factories import token_for
    return {"Authorization": f"Bearer {token_for(user)}"}


def _manual(client, user, **kw):
    body = {"title": "Sidebar flickers", "ticketType": "ui", **kw}
    return client.post("/api/feedback/manual", headers=_h(user), json=body)


class TestManual:
    def test_create_lands_in_new(self, client, db_session, test_user):
        r = _manual(client, test_user, body="Steps...", priority="high", assigneeId=str(test_user.id))
        assert r.status_code == 201
        row = r.json()
        assert (row["devStatus"], row["ticketType"], row["title"], row["priority"], row["intakeChannel"]) == (
            "new", "ui", "Sidebar flickers", "high", "web_app")
        fb = db_session.get(SuggestionFeedback, row["id"])
        assert fb.feedbackType == FeedbackType.manual_ui and fb.pipeline == "manual"
        kinds = [e.kind for e in db_session.query(FeedbackEvent).filter(FeedbackEvent.feedbackId == fb.id)]
        assert kinds == ["created"]

    @pytest.mark.parametrize("bad", [{"ticketType": "bug"}, {"priority": "urgent"}, {"title": ""}])
    def test_validation(self, client, test_user, bad):
        assert _manual(client, test_user, **bad).status_code == 422

    def test_team_only(self, client, test_user, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", "")
        assert _manual(client, test_user).status_code == 403


class TestCommentsAndEvents:
    def test_comment_thread(self, client, test_user):
        fid = _manual(client, test_user).json()["id"]
        assert client.post(f"/api/feedback/{fid}/comments", headers=_h(test_user),
                           json={"body": " Reproduced "}).status_code == 201
        thread = client.get(f"/api/feedback/{fid}/comments", headers=_h(test_user)).json()
        assert [c["body"] for c in thread] == ["Reproduced"]
        assert thread[0]["authorName"] == test_user.name
        rows = client.get("/api/feedback/dashboard", headers=_h(test_user)).json()["rows"]
        assert next(r for r in rows if r["id"] == fid)["commentCount"] == 1
        assert client.post(f"/api/feedback/{uuid4()}/comments", headers=_h(test_user),
                           json={"body": "x"}).status_code == 404

    def test_changes_are_logged(self, client, test_user):
        h = _h(test_user)
        fid = _manual(client, test_user).json()["id"]
        client.patch(f"/api/feedback/{fid}", headers=h, json={"priority": "high", "body": "long text"})
        client.patch(f"/api/feedback/{fid}", headers=h, json={"priority": "high"})  # no-op: not logged
        client.patch(f"/api/feedback/{fid}/status", headers=h, json={"devStatus": "in_progress"})
        client.patch(f"/api/feedback/{fid}/status", headers=h, json={"devStatus": "done", "resolutionNote": "PR #81"})
        ev = client.get(f"/api/feedback/{fid}/events", headers=h).json()
        assert [(e["kind"], e["fromValue"], e["toValue"]) for e in ev] == [
            ("created", None, "web_app"),
            ("body", None, None),
            ("priority", "med", "high"),
            ("status", "new", "in_progress"),
            ("status", "in_progress", "done"),
            ("resolutionNote", None, "PR #81"),
        ]
        assert all(e["actor"] in (test_user.email,) for e in ev)


class TestAttachments:
    @pytest.fixture(autouse=True)
    def _tmp_uploads(self, tmp_path, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_UPLOAD_DIR", str(tmp_path))
        self.dir = tmp_path

    def test_upload_list_download(self, client, test_user):
        h = _h(test_user)
        fid = _manual(client, test_user).json()["id"]
        r = client.post(f"/api/feedback/{fid}/attachments", headers=h, files=[
            ("files", ("shot.png", b"\x89PNG....", "image/png")),
            ("files", ("repro.mp4", b"0" * 1000, "video/mp4")),
        ])
        assert r.status_code == 201
        atts = r.json()
        assert [(a["kind"], a["filename"], a["sizeBytes"]) for a in atts] == [
            ("image", "shot.png", 8), ("video", "repro.mp4", 1000)]
        assert len(list(self.dir.rglob("*.*"))) == 2
        listed = client.get(f"/api/feedback/{fid}/attachments", headers=h).json()
        assert [a["id"] for a in listed] == [a["id"] for a in atts]
        dl = client.get(f"/api/feedback/attachments/{atts[0]['id']}", headers=h)
        assert dl.status_code == 200 and dl.content == b"\x89PNG...." and dl.headers["content-type"] == "image/png"
        rows = client.get("/api/feedback/dashboard", headers=h).json()["rows"]
        assert next(x for x in rows if x["id"] == fid)["attachmentCount"] == 2

    def test_rejects_wrong_type(self, client, test_user):
        fid = _manual(client, test_user).json()["id"]
        r = client.post(f"/api/feedback/{fid}/attachments", headers=_h(test_user),
                        files=[("files", ("x.pdf", b"%PDF", "application/pdf"))])
        assert r.status_code == 415
        assert not list(self.dir.rglob("*.*"))

    def test_rejects_too_large_and_cleans_up(self, client, test_user, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_UPLOAD_MAX_MB", 1)
        fid = _manual(client, test_user).json()["id"]
        h = _h(test_user)  # before the upload: minting a session commits the shared test DB session
        r = client.post(f"/api/feedback/{fid}/attachments", headers=h, files=[
            ("files", ("ok.png", b"x", "image/png")),
            ("files", ("big.mp4", b"0" * (1024 * 1024 + 1), "video/mp4")),
        ])
        assert r.status_code == 413
        assert not list(self.dir.rglob("*.*"))
        assert client.get(f"/api/feedback/{fid}/attachments", headers=h).json() == []

    @pytest.mark.parametrize("name,mime", [("x.svg", "image/svg+xml"), ("x.html", "text/html"), ("x.bmp", "image/bmp")])
    def test_rejects_scriptable_and_unlisted_images(self, client, test_user, name, mime):
        fid = _manual(client, test_user).json()["id"]
        r = client.post(f"/api/feedback/{fid}/attachments", headers=_h(test_user),
                        files=[("files", (name, b"<svg onload=alert(1)>", mime))])
        assert r.status_code == 415

    def test_any_failure_cleans_up_saved_files(self, client, test_user, monkeypatch):
        from app.services import feedback_uploads
        real, calls = feedback_uploads.save_upload, []

        async def flaky(f, key):
            calls.append(key)
            if len(calls) == 2:
                raise OSError("disk full")
            return await real(f, key)
        monkeypatch.setattr(feedback_uploads, "save_upload", flaky)
        fid = _manual(client, test_user).json()["id"]
        with pytest.raises(OSError):
            client.post(f"/api/feedback/{fid}/attachments", headers=_h(test_user), files=[
                ("files", ("a.png", b"x", "image/png")), ("files", ("b.png", b"y", "image/png"))])
        assert not list(self.dir.rglob("*.*"))

    def test_download_team_only(self, client, test_user, monkeypatch):
        fid = _manual(client, test_user).json()["id"]
        att = client.post(f"/api/feedback/{fid}/attachments", headers=_h(test_user),
                          files=[("files", ("s.png", b"x", "image/png"))]).json()[0]
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", "")
        assert client.get(f"/api/feedback/attachments/{att['id']}", headers=_h(test_user)).status_code == 403


class TestTicketNumberAndSearch:
    def test_numbers_increase_and_search(self, client, test_user):
        h = _h(test_user)
        a = _manual(client, test_user, title="Outlook digest broken").json()
        b = _manual(client, test_user, title="Keyboard shortcut", body="accept with a key").json()
        assert b["ticketNumber"] > a["ticketNumber"] > 0
        search = lambda term: [r["id"] for r in client.get(  # noqa: E731
            "/api/feedback/dashboard", headers=h, params={"q": term}).json()["rows"]]
        assert search("outlook") == [a["id"]]
        assert search("with a key") == [b["id"]]
        assert search(f"FB-{a['ticketNumber']}") == [a["id"]]
        assert search(str(b["ticketNumber"])) == [b["id"]]


class TestReviewRoundEvents:
    def test_overdue_reason_and_review_logged(self, client, test_user):
        h = _h(test_user)
        fid = _manual(client, test_user).json()["id"]
        client.patch(f"/api/feedback/{fid}", headers=h,
                     json={"devTargetDate": "2026-12-01", "overdueReason": " waiting on Gmail API quota "})
        client.patch(f"/api/feedback/{fid}/status", headers=h,
                     json={"devStatus": "long_term", "reviewTrigger": "after v5", "overdueReason": "deprioritised"})
        ev = [(e["kind"], e["toValue"]) for e in client.get(f"/api/feedback/{fid}/events", headers=h).json()]
        assert ("overdue_reason", "waiting on Gmail API quota") in ev
        assert ("overdue_reason", "deprioritised") in ev
        assert any(k == "reviewOn" for k, _ in ev)
        assert ("status", "long_term") in ev

    def test_default_upload_cap_is_20mb(self):
        from app.config import Settings
        assert Settings.model_fields["FEEDBACK_UPLOAD_MAX_MB"].default == 20
