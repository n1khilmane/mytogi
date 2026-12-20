"""Seed synthetic users + data for the Locust load test.

Run inside the api container (repo mounted at /app):

    python scripts/loadtest_seed.py --count 50 --out loadtest_users.json

Safety properties (see docs/rollout-plans/05-ui-scaling.md, "Load testing"):
- Users are created with googleAccessToken=None, which excludes them from every
  Celery scan sweep (jobs/tasks.py filters on googleAccessToken.isnot(None)), so
  no Gmail or Gemini call can ever fire for them.
- All seeded rows belong to the synthetic users; every exercised endpoint is
  user-scoped, so real users' data is never read or written.
- Idempotent: an existing loadtest user is reused, its JWT re-minted.

The seeded shape makes the sidebar GETs return real rows:
- per user, THREADS_PER_USER threads; each has a completed user commitment
  (opens the pending-actions WOO gate + fills the auto-completed/Undo bucket),
  an open detected user commitment (contextual-commitments), and two detected
  counterparty WOOs (pending-actions feed + accept/dismiss mutation pool).
- one commitment with a past reminderDate (reminders bucket).
- TASKS_PER_USER pending tasks (GET /api/tasks + complete-mutation pool).
"""
import argparse
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import create_access_token
from app.database import SessionLocal
from app.models import (
    Commitment,
    CommitmentDirection,
    CommitmentStatus,
    CommitmentType,
    Context,
    ContextType,
    OutputClass,
    Task,
    TaskSource,
    TaskStatus,
    User,
)

EMAIL_TEMPLATE = "loadtest+{n:03d}@loadtest.invalid"
THREADS_PER_USER = 5
TASKS_PER_USER = 10


def _hex_id() -> str:
    return uuid.uuid4().hex[:16]


def seed_user(db, n: int) -> dict:
    email = EMAIL_TEMPLATE.format(n=n)
    user = db.query(User).filter(User.email == email).first()
    created = user is None
    if created:
        user = User(email=email, name=f"Load Test {n:03d}", googleAccessToken=None)
        db.add(user)
        db.flush()

    threads = []
    if created:
        context = Context(userId=user.id, type=ContextType.deal, name=f"Loadtest Deal {n:03d}")
        db.add(context)
        db.flush()

        now = datetime.now(timezone.utc)
        for t in range(THREADS_PER_USER):
            thread_id = _hex_id()
            msg_a, msg_b = _hex_id(), _hex_id()
            common = dict(
                userId=user.id,
                primaryContextId=context.id,
                sourceThreadId=thread_id,
                type=CommitmentType.standard,
            )
            # Completed user commitment: opens the WOO gate for this thread and
            # (closureChannel=outbound_match, recent completedAt) fills the
            # auto-completed/Undo bucket of pending-actions.
            db.add(Commitment(
                title=f"Send recap {t}", description="Send the meeting recap",
                status=CommitmentStatus.completed, outputClass=OutputClass.user_commitment,
                direction=CommitmentDirection.made, sourceId=msg_a,
                closureChannel="outbound_match", completedAt=now - timedelta(minutes=30),
                **common,
            ))
            # Open detected user commitment: contextual-commitments row.
            db.add(Commitment(
                title=f"Send pricing {t}", description="Send the updated pricing",
                status=CommitmentStatus.detected, outputClass=OutputClass.user_commitment,
                direction=CommitmentDirection.made, sourceId=msg_a,
                **common,
            ))
            # Two detected counterparty WOOs: pending-actions feed + mutation pool.
            for w in range(2):
                db.add(Commitment(
                    title=f"Waiting on contract {t}.{w}",
                    description="Counterparty to return the signed contract",
                    status=CommitmentStatus.detected,
                    outputClass=OutputClass.counterparty_commitment,
                    direction=CommitmentDirection.received, sourceId=msg_b,
                    **common,
                ))
            threads.append({"threadId": thread_id, "messageId": msg_a})

        # One due reminder (pending-actions reminders bucket).
        db.add(Commitment(
            userId=user.id, primaryContextId=context.id,
            title="Chase the invoice", description="Chase the overdue invoice",
            status=CommitmentStatus.detected, outputClass=OutputClass.user_commitment,
            direction=CommitmentDirection.made, type=CommitmentType.standard,
            sourceId=_hex_id(), sourceThreadId=_hex_id(),
            reminderDate=now - timedelta(hours=2),
        ))

        for i in range(TASKS_PER_USER):
            db.add(Task(
                userId=user.id, title=f"Loadtest task {i}",
                status=TaskStatus.pending, priority=50, source=TaskSource.email,
            ))
    else:
        rows = (
            db.query(Commitment.sourceThreadId, Commitment.sourceId)
            .filter(
                Commitment.userId == user.id,
                Commitment.outputClass == OutputClass.user_commitment,
                Commitment.sourceThreadId.isnot(None),
            )
            .distinct().limit(THREADS_PER_USER).all()
        )
        threads = [{"threadId": tid, "messageId": mid} for tid, mid in rows]

    return {
        "id": str(user.id),
        "email": email,
        "jwt": create_access_token(str(user.id)),
        "threads": threads,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--out", default="loadtest_users.json")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        users = [seed_user(db, n) for n in range(args.count)]
        db.commit()
    finally:
        db.close()

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(users, fh, indent=2)
    print(f"Seeded {len(users)} loadtest users -> {args.out}")


if __name__ == "__main__":
    main()
