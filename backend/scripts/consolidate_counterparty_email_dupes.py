"""One-off migration: consolidate duplicate counterparty (waiting-on) commitments
that share the SAME email + SAME counterparty into a single row.

Backstory: counterparty_commitment atomics bypass the Composition Layer, so one
email could spawn several near-duplicate "waiting on {X}" rows (Maya/mpg feedback:
one thread showed 5 "John" cards). The detection-time guard
(ENABLE_COUNTERPARTY_EMAIL_DEDUP) prevents NEW duplicates; this script cleans up the
EXISTING ones already in the DB.

Rule (mirrors the guard exactly — per EMAIL, per counterparty):
  group open counterparty_commitments by (userId, sourceId, counterparty key)
  -> keep the EARLIEST (createdAt asc); fold the rest into the keeper's
     compositionMetadata.folded_atomics; dismiss the rest
     (status=dismissed, expiryReason='email_dedup_migration'); and DELETE each
     dismissed row's backing pending Task (else it strands in AwaitingView —
     Task.commitmentId has no FK cascade). Deleting (not completing) avoids sending
     a false "counterparty finished" completion signal.

NOTE: per-email only. A counterparty with rows across DIFFERENT emails in one thread
stays as one row per email (that residue is for the user-driven Merge feature).

SAFE BY DEFAULT: dry-run unless --apply is passed. Idempotent (re-runs are no-ops).
NEVER deletes commitment rows (dismiss = soft). Deletes only the stranded duplicate
Tasks (their subtasks cascade). Wrap-around transaction; rolls back on any error.

Usage (from backend/ directory):
    python -m scripts.consolidate_counterparty_email_dupes                 # dry-run, all users
    python -m scripts.consolidate_counterparty_email_dupes --user maya   # dry-run, one user
    python -m scripts.consolidate_counterparty_email_dupes --apply         # EXECUTE, all users
    python -m scripts.consolidate_counterparty_email_dupes --user maya --apply
"""
import argparse
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app.database import SessionLocal
from app.models import (
    Commitment,
    CommitmentStatus,
    OutputClass,
    Task,
    TaskStatus,
    User,
)


def _counterparty_key(c: Commitment) -> Optional[str]:
    """Match key mirroring post_processor._find_open_counterparty_row: email/domain
    preferred, else name. None when neither is present (can't scope safely)."""
    email = (c.counterpartyEmailOrDomain or "").strip().lower()
    if email:
        return f"email:{email}"
    name = (c.counterpartyName or "").strip().lower()
    if name:
        return f"name:{name}"
    return None


def _fold_into(keeper: Commitment, dropped: Commitment) -> None:
    """Preserve the dropped row's text on the keeper (mirrors _fold_atomic_into)."""
    meta = dict(keeper.compositionMetadata or {})
    folded = list(meta.get("folded_atomics", []))
    folded.append({
        "description": dropped.description,
        "source_text": dropped.sourceText,
        "title": dropped.title,
        "merged_source_commitment_id": str(dropped.id),
    })
    meta["folded_atomics"] = folded
    keeper.compositionMetadata = meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Execute the consolidation. Omit for a read-only dry-run.")
    parser.add_argument("--user", default=None,
                        help="Only process users whose email contains this substring.")
    args = parser.parse_args()

    db = SessionLocal()
    now = datetime.now(timezone.utc)
    OPEN_TASK_STATES = (TaskStatus.pending, TaskStatus.needs_attention,
                        TaskStatus.not_categorized, TaskStatus.scheduled)
    try:
        q = db.query(Commitment).filter(
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.dismissedAt.is_(None),
            Commitment.expiredAt.is_(None),
        )
        if args.user:
            user_ids = [u.id for u in db.query(User.id).filter(User.email.ilike(f"%{args.user}%")).all()]
            if not user_ids:
                print(f"No users match --user '{args.user}'. Nothing to do.")
                return 0
            q = q.filter(Commitment.userId.in_(user_ids))

        rows: List[Commitment] = q.all()

        # Group by (userId, sourceId, counterparty key). Rows lacking a sourceId or a
        # counterparty key can't be scoped safely -> skipped.
        groups: Dict[Tuple, List[Commitment]] = defaultdict(list)
        skipped = 0
        for c in rows:
            key = _counterparty_key(c)
            if not c.sourceId or key is None:
                skipped += 1
                continue
            groups[(c.userId, c.sourceId, key)].append(c)

        dup_groups = {k: v for k, v in groups.items() if len(v) > 1}

        print(f"Scanned {len(rows)} open counterparty commitments"
              f"{f' for users matching {args.user!r}' if args.user else ''}.")
        print(f"  {len(dup_groups)} (email, counterparty) group(s) have duplicates; "
              f"{skipped} row(s) skipped (no sourceId / counterparty key).")
        if not dup_groups:
            print("Nothing to consolidate.")
            return 0

        total_dismissed = 0
        total_tasks_deleted = 0
        for (user_id, source_id, key), members in dup_groups.items():
            members.sort(key=lambda c: (c.createdAt or now, str(c.id)))
            keeper, extras = members[0], members[1:]
            print(f"\n[{key}] email={source_id[:20]} user={str(user_id)[:8]}"
                  f" — keep {str(keeper.id)[:8]} ({(keeper.description or '')[:44]!r}),"
                  f" fold+dismiss {len(extras)}:")
            for ex in extras:
                tasks = db.query(Task).filter(
                    Task.commitmentId == ex.id,
                    Task.userId == user_id,
                    Task.status.in_(OPEN_TASK_STATES),
                ).all()
                print(f"    - {str(ex.id)[:8]} ({(ex.description or '')[:44]!r})"
                      f" — {len(tasks)} backing task(s) to delete")
                if args.apply:
                    _fold_into(keeper, ex)
                    ex.status = CommitmentStatus.dismissed
                    ex.dismissedAt = now
                    ex.expiryReason = "email_dedup_migration"
                    for t in tasks:
                        db.delete(t)  # cascades subtasks; telemetry.taskId -> SET NULL
                total_dismissed += 1
                total_tasks_deleted += len(tasks)

        if args.apply:
            db.commit()
            print(f"\nAPPLIED: dismissed {total_dismissed} duplicate commitment(s), "
                  f"deleted {total_tasks_deleted} stranded task(s). "
                  f"{len(dup_groups)} group(s) now have 1 row each.")
        else:
            print(f"\nDRY-RUN: would dismiss {total_dismissed} duplicate commitment(s) "
                  f"and delete {total_tasks_deleted} stranded task(s). "
                  f"Re-run with --apply to execute.")
        return 0
    except Exception as e:
        db.rollback()
        print(f"Consolidation FAILED (rolled back): {e}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
