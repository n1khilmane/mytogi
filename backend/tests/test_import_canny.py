"""Canny CSV import (scripts/import_canny.py)."""
from datetime import date

import pytest

from app.models import FeedbackComment, FeedbackEvent, FeedbackType, SuggestionFeedback
from scripts.import_canny import IMPORT_NOTE, TYPE_REVIEW_LINE, import_posts

POSTS = [
    {"ID": "p1", "Title": "Dark mode", "Details": "Please", "Status": "planned", "Owner Email": "",
     "ETA": "2099-12-01", "Created At": "2026-05-01T10:00:00Z", "URL": "https://canny.io/p/p1",
     "Tags": "ui", "Category": "Design", "Votes": "12"},
    {"ID": "p2", "Title": "Sync bug", "Details": "", "Status": "in progress", "Owner Email": "",
     "ETA": "", "Created At": "", "URL": "", "Tags": "", "Category": "", "Votes": ""},
    {"ID": "p3", "Title": "Digest", "Details": "", "Status": "complete", "Owner Email": "", "ETA": "",
     "Created At": "", "URL": "", "Tags": "", "Category": "", "Votes": ""},
    {"ID": "p4", "Title": "Old", "Details": "", "Status": "closed", "Owner Email": "", "ETA": "",
     "Created At": "", "URL": "", "Tags": "", "Category": "", "Votes": ""},
    {"ID": "p5", "Title": "Weird", "Details": "", "Status": "someday", "Owner Email": "", "ETA": "",
     "Created At": "", "URL": "", "Tags": "", "Category": "", "Votes": ""},
]
COMMENTS = [{"Post ID": "p1", "Author Name": "Dana", "Value": "+1", "Created At": "2026-05-02T09:00:00Z"}]


def _imported(db):
    rows = db.query(SuggestionFeedback).filter(SuggestionFeedback.intakeChannel == "canny_import").all()
    return {r.originalSuggestion["canny"]["id"]: r for r in rows}


def test_maps_statuses_fields_and_comments(db_session, test_user):
    posts = [dict(p) for p in POSTS]
    posts[0]["Owner Email"] = test_user.email.upper()
    res = import_posts(db_session, test_user, posts, COMMENTS)
    assert (res.created, res.comments, res.unknown_status) == (5, 1, ["p5: someday"])
    got = _imported(db_session)
    assert {k: v.devStatus for k, v in got.items()} == {
        "p1": "long_term", "p2": "in_progress", "p3": "verifying", "p4": "done", "p5": "long_term"}
    p1 = got["p1"]
    assert p1.feedbackType == FeedbackType.manual_backend
    assert p1.assigneeId == test_user.id
    assert p1.devTargetDate == date(2099, 12, 1)
    assert p1.createdAt.year == 2026 and p1.createdAt.month == 5
    assert TYPE_REVIEW_LINE in p1.body and "Tags: ui · Category: Design · Votes: 12" in p1.body
    assert "https://canny.io/p/p1" in p1.body
    assert p1.reviewOn is not None and "import meeting" in p1.reviewTrigger
    assert got["p2"].devStartDate is not None
    assert got["p3"].verifyStep == "founders"
    assert got["p4"].resolutionNote == IMPORT_NOTE and got["p4"].completedAt is not None
    comment = db_session.query(FeedbackComment).filter(FeedbackComment.feedbackId == p1.id).one()
    assert comment.body == "Dana (Canny): +1"
    assert db_session.query(FeedbackEvent).filter(FeedbackEvent.feedbackId == p1.id).one().toValue == "canny_import"


def test_rerun_skips_imported(db_session, test_user):
    import_posts(db_session, test_user, POSTS[:2])
    res = import_posts(db_session, test_user, POSTS)
    assert (res.created, res.skipped) == (3, 2)
    assert len(_imported(db_session)) == 5


def test_dry_run_writes_nothing(db_session, test_user):
    res = import_posts(db_session, test_user, POSTS, dry_run=True)
    assert res.created == 5
    assert _imported(db_session) == {}


def test_missing_columns(db_session, test_user):
    with pytest.raises(ValueError, match="missing columns"):
        import_posts(db_session, test_user, [{"Name": "x"}])


def test_duplicate_post_in_csv_imports_once(db_session, test_user):
    res = import_posts(db_session, test_user, [POSTS[0], dict(POSTS[0])])
    assert (res.created, res.skipped) == (1, 1)


def test_past_eta_is_kept_as_text_not_target(db_session, test_user):
    post = dict(POSTS[1], ETA="2020-01-15")
    import_posts(db_session, test_user, [post])
    p2 = _imported(db_session)["p2"]
    assert p2.devTargetDate is None
    assert "Canny ETA (passed): 2020-01-15" in p2.body
