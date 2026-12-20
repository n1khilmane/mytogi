"""Build labeled spam corpus for kill_filter tests.

Pulls SuggestionFeedback rows where the user flagged an email as spam (either
`reasonCategory='spam'` or `reasonText ILIKE '%spam%'`), then re-fetches the
raw email body for each one using the affected user's stored OAuth tokens.

Output: tests/fixtures/spam_corpus.json — a list of
    {
      "label": "spam",
      "user_id": "...",
      "gmail_message_id": "...",
      "thread_id": "...",
      "subject": "...",
      "from": "...",
      "body": "...",
      "headers": {"List-Unsubscribe": ..., ...},
      "feedback_reason": "spam" | "...",
      "feedback_text": "...",
    }

Run from backend/:
    python -m scripts.build_spam_corpus --out tests/fixtures/spam_corpus.json

The script is read-only on the DB and only performs Gmail GET calls. It skips
rows whose email is no longer retrievable (deleted/trashed).
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from googleapiclient.errors import HttpError
from sqlalchemy import or_

from app.database import SessionLocal
from app.models import EmailProcessed, SuggestionFeedback, User
from app.services.gmail.gmail import _extract_email_body, get_gmail_service

INTERESTING_HEADERS = {
    "list-unsubscribe",
    "list-unsubscribe-post",
    "x-mailer",
    "precedence",
    "auto-submitted",
    "x-mailchimp-id",
    "x-sg-eid",
    "x-hs-campaign-id",
    "x-mkto-id",
}


def _filter_headers(headers: List[Dict[str, str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for h in headers or []:
        name = (h.get("name") or "").lower()
        if name in INTERESTING_HEADERS:
            out[name] = h.get("value", "")
    return out


async def _fetch_one(db, fb: SuggestionFeedback, email: EmailProcessed) -> Optional[Dict[str, Any]]:
    user = db.query(User).filter(User.id == fb.userId).first()
    if user is None:
        return None
    try:
        gmail = await get_gmail_service(user, db)
    except Exception as e:
        print(f"  skip {email.emailId}: gmail auth failed: {e}", file=sys.stderr)
        return None
    try:
        msg = gmail.users().messages().get(
            userId="me", id=email.emailId, format="full"
        ).execute()
    except HttpError as e:
        print(f"  skip {email.emailId}: gmail get failed: {e}", file=sys.stderr)
        return None
    headers = msg.get("payload", {}).get("headers", [])
    body = _extract_email_body(msg)
    return {
        "label": "spam",
        "user_id": str(fb.userId),
        "gmail_message_id": email.emailId,
        "thread_id": email.threadId,
        "subject": email.subject,
        "from": email.from_,
        "body": body,
        "headers": _filter_headers(headers),
        "feedback_reason": fb.reasonCategory,
        "feedback_text": fb.reasonText,
    }


async def main_async(out_path: Path) -> int:

    db = SessionLocal()
    try:
        q = (
            db.query(SuggestionFeedback, EmailProcessed)
            .join(EmailProcessed, EmailProcessed.id == SuggestionFeedback.emailProcessedId)
            .filter(
                or_(
                    SuggestionFeedback.reasonCategory == "spam",
                    SuggestionFeedback.reasonText.ilike("%spam%"),
                )
            )
            .order_by(SuggestionFeedback.createdAt.desc())
        )
        rows = q.all()
        print(f"Found {len(rows)} spam-flagged feedback rows", file=sys.stderr)

        corpus: List[Dict[str, Any]] = []
        seen_msg_ids = set()
        for fb, email in rows:
            if email.emailId in seen_msg_ids:
                continue  # multiple feedbacks on same email
            seen_msg_ids.add(email.emailId)
            entry = await _fetch_one(db, fb, email)
            if entry is not None:
                corpus.append(entry)
                print(f"  + {email.emailId[:16]} {email.subject[:60]!r}", file=sys.stderr)

        out_path.write_text(json.dumps(corpus, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {len(corpus)} entries to {out_path}", file=sys.stderr)
        return 0
    finally:
        db.close()


def main() -> int:
    import asyncio
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output JSON path")
    args = ap.parse_args()
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return asyncio.run(main_async(out_path))


if __name__ == "__main__":
    sys.exit(main())
