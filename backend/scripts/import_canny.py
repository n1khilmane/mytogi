"""One-off import of Canny posts into the feedback tracker (docs/specs/feedback-tracker/spec.md,
"Retiring Canny").

Each post becomes a manual ticket (intakeChannel=canny_import) with an activity entry
and a link back to the original post. Safe to re-run: posts already imported (matched
by Canny post id, stored in originalSuggestion.canny.id) are skipped.

Status mapping:
    open / under review / planned  -> long_term   (bulk import must not trip the New limit;
                                                   review date = FEEDBACK_LONG_TERM_REVIEW_DAYS out)
    in progress                    -> in_progress
    complete                       -> verifying, step founders (built, waiting for founder check)
    closed                         -> done, note "Imported from Canny"
Type is not in Canny: tickets import as Backend with a line asking to check it during the
import review. Tags, category and votes go into the description as one line.

Run from backend/ (posts CSV from Canny's export; comments CSV optional):
    python -m scripts.import_canny --posts canny_posts.csv --as nikhil@example.com --dry-run
    python -m scripts.import_canny --posts canny_posts.csv --comments canny_comments.csv --as nikhil@example.com

Column names are matched case-insensitively against the aliases below; check them
against a real export first (the script lists the columns it could not find).
"""
import argparse
import csv
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.models import FeedbackComment, FeedbackEvent, FeedbackType, SuggestionFeedback, User

POST_COLUMNS = {
    "id": ("id", "post id", "postid"),
    "title": ("title",),
    "details": ("details", "description", "body"),
    "status": ("status",),
    "owner_email": ("owner email", "owner", "assignee email"),
    "eta": ("eta",),
    "created": ("created at", "created", "date"),
    "url": ("url", "post url", "link"),
    "tags": ("tags",),
    "category": ("category",),
    "votes": ("votes", "score", "vote count"),
}
COMMENT_COLUMNS = {
    "post_id": ("post id", "postid", "post"),
    "author": ("author name", "author", "author email"),
    "value": ("value", "comment", "text", "body"),
    "created": ("created at", "created", "date"),
}
REQUIRED_POST = ("id", "title", "status")

STATUS_MAP = {
    "open": "long_term",
    "under review": "long_term",
    "planned": "long_term",
    "in progress": "in_progress",
    "complete": "verifying",
    "closed": "done",
}
IMPORT_NOTE = "Imported from Canny"
TYPE_REVIEW_LINE = "Type not set in Canny: check UI or Backend during the import review."


@dataclass
class ImportResult:
    created: int = 0
    skipped: int = 0
    comments: int = 0
    unknown_status: List[str] = field(default_factory=list)


def _resolve(header: Iterable[str], aliases: Dict[str, tuple]) -> Dict[str, Optional[str]]:
    lowered = {h.strip().lower(): h for h in header}
    return {key: next((lowered[a] for a in names if a in lowered), None) for key, names in aliases.items()}


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value or not value.strip():
        return None
    v = value.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            dt = datetime.fromisoformat(v) if fmt is None else datetime.strptime(v, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _parse_date(value: Optional[str]) -> Optional[date]:
    dt = _parse_dt(value)
    return dt.date() if dt else None


def _already_imported(db: Session) -> set:
    rows = db.query(SuggestionFeedback.originalSuggestion).filter(
        SuggestionFeedback.intakeChannel == "canny_import").all()
    return {(r[0] or {}).get("canny", {}).get("id") for r in rows}


def import_posts(db: Session, importer: User, posts: List[Dict[str, str]],
                 comments: Optional[List[Dict[str, str]]] = None, dry_run: bool = False) -> ImportResult:
    """Create tickets for posts not imported yet. Commits unless dry_run."""
    from app.feedback_helpers import default_review_on
    from app.routes.feedback import is_feedback_team

    result = ImportResult()
    if not posts:
        return result
    cols = _resolve(posts[0].keys(), POST_COLUMNS)
    missing = [k for k in REQUIRED_POST if cols[k] is None]
    if missing:
        raise ValueError(f"posts CSV is missing columns {missing}; found {list(posts[0].keys())}")
    get = lambda row, key: (row.get(cols[key]) or "").strip() if cols[key] else ""  # noqa: E731

    team_by_email = {u.email.lower(): u for u in db.query(User).all() if is_feedback_team(u)}
    done_ids = _already_imported(db)
    by_canny_id: Dict[str, SuggestionFeedback] = {}
    now = datetime.now(timezone.utc)

    for row in posts:
        canny_id = get(row, "id")
        if not canny_id or canny_id in done_ids:
            result.skipped += 1
            continue
        raw_status = get(row, "status").lower()
        status = STATUS_MAP.get(raw_status)
        if status is None:
            result.unknown_status.append(f"{canny_id}: {raw_status or '(empty)'}")
            status = "long_term"
        extras = [f"{label}: {get(row, key)}" for key, label in
                  (("tags", "Tags"), ("category", "Category"), ("votes", "Votes")) if get(row, key)]
        body_parts = [get(row, "details"), TYPE_REVIEW_LINE]
        if extras:
            body_parts.append(" · ".join(extras))
        # A past ETA would make the ticket overdue on import day; keep it as text only.
        eta = _parse_date(get(row, "eta"))
        if eta and eta < now.date():
            body_parts.append(f"Canny ETA (passed): {eta.isoformat()}")
            eta = None
        if get(row, "url"):
            body_parts.append(f"Canny post: {get(row, 'url')}")
        owner = team_by_email.get(get(row, "owner_email").lower())
        fb = SuggestionFeedback(
            userId=importer.id,
            feedbackType=FeedbackType.manual_backend,
            pipeline="manual",
            area="backend",  # matches create_manual_ticket: manual type is the area
            intakeChannel="canny_import",
            title=get(row, "title")[:200] or f"Canny post {canny_id}",
            body="\n\n".join(p for p in body_parts if p),
            assigneeId=owner.id if owner else None,
            devTargetDate=eta,
            devStatus=status,
            devStatusAt=now,
            devStatusBy="canny_import",
            originalSuggestion={"canny": {"id": canny_id, "url": get(row, "url") or None, "status": raw_status}},
        )
        created = _parse_dt(get(row, "created"))
        if created:
            fb.createdAt = created
        if status == "long_term":
            fb.reviewOn = default_review_on(now.date())
            fb.reviewTrigger = "Imported from Canny: review at the import meeting"
        if status == "in_progress":
            fb.devStartDate = now.date()
        if status == "verifying":
            fb.verifyStep = "founders"
        if status == "done":
            fb.completedAt = now
            fb.resolutionNote = IMPORT_NOTE
        db.add(fb)
        db.flush()
        db.add(FeedbackEvent(feedbackId=fb.id, actor=importer.email, kind="created", toValue="canny_import"))
        by_canny_id[canny_id] = fb
        done_ids.add(canny_id)  # a post listed twice in the CSV imports once
        result.created += 1

    if comments:
        ccols = _resolve(comments[0].keys(), COMMENT_COLUMNS)
        cget = lambda row, key: (row.get(ccols[key]) or "").strip() if ccols[key] else ""  # noqa: E731
        for row in comments:
            fb = by_canny_id.get(cget(row, "post_id"))
            text = cget(row, "value")
            if fb is None or not text:
                continue
            c = FeedbackComment(feedbackId=fb.id, authorId=importer.id,
                                body=f"{cget(row, 'author') or 'Canny user'} (Canny): {text}")
            created = _parse_dt(cget(row, "created"))
            if created:
                c.createdAt = created
            db.add(c)
            result.comments += 1

    if dry_run:
        db.rollback()
    else:
        db.commit()
    return result


def _read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Import a Canny CSV export into the feedback tracker.")
    parser.add_argument("--posts", required=True, help="Canny posts CSV")
    parser.add_argument("--comments", help="Canny comments CSV (optional; pass it in the same run as "
                        "--posts: comments attach only to posts created in this run)")
    parser.add_argument("--as", dest="as_email", required=True, help="Team member the tickets are filed as")
    parser.add_argument("--dry-run", action="store_true", help="Parse and map, then roll back")
    args = parser.parse_args(argv)

    from app.database import SessionLocal

    db = SessionLocal()
    try:
        importer = db.query(User).filter(User.email == args.as_email).first()
        if importer is None:
            print(f"No user with email {args.as_email}", file=sys.stderr)
            return 1
        res = import_posts(db, importer, _read_csv(args.posts),
                           _read_csv(args.comments) if args.comments else None, dry_run=args.dry_run)
    finally:
        db.close()
    print(f"{'Would create' if args.dry_run else 'Created'} {res.created} tickets, {res.comments} comments; "
          f"skipped {res.skipped} (already imported or no id).")
    if res.unknown_status:
        print("Unknown statuses (imported as Long Term):\n  " + "\n  ".join(res.unknown_status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
