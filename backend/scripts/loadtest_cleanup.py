"""Delete every loadtest user (loadtest+NNN@loadtest.invalid) and their rows.

Run inside the api container:

    python scripts/loadtest_cleanup.py

Every table's userId FK is ondelete=CASCADE, so deleting the users removes all
their rows (tasks, commitments, contexts, event logs, ...). Touches only
loadtest users.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal
from app.models import User

EMAIL_PATTERN = "loadtest+%@loadtest.invalid"


def main() -> None:
    db = SessionLocal()
    try:
        n = (
            db.query(User)
            .filter(User.email.like(EMAIL_PATTERN))
            .delete(synchronize_session=False)
        )
        db.commit()
        print(f"Deleted {n} loadtest users (dependent rows cascaded).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
