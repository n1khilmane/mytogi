"""The only hook the live scan calls: record a message's addressing for the shadow
To-vs-CC rules. No-op when ARCHITECTURE_SHADOW_ENABLED is off. Runs in a SAVEPOINT and
swallows every error, so it can never abort or roll back the scan's transaction.
"""
from datetime import datetime, timezone
from email.utils import getaddresses

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ArchitectureMessage
from app.utils import get_logger

logger = get_logger()


def _addresses(*values: str | None) -> list[str]:
    seen: dict[str, None] = {}
    for _name, addr in getaddresses([v for v in values if v]):
        addr = addr.strip().lower()
        if "@" in addr:
            seen.setdefault(addr, None)
    return list(seen)


def _header(headers: list[dict], name: str) -> str | None:
    name = name.lower()
    return next((h.get("value") for h in headers or [] if (h.get("name") or "").lower() == name), None)


def capture_message(
    db: Session, *, user_id, message_id: str, thread_id: str | None, headers: list[dict],
    direction: str, internal_date_ms: str | int | None = None,
) -> None:
    """`headers` is the Gmail payload header list ([{name, value}, ...])."""
    if not settings.ARCHITECTURE_SHADOW_ENABLED:
        return
    try:
        sent_at = (
            datetime.fromtimestamp(int(internal_date_ms) / 1000, tz=timezone.utc)
            if internal_date_ms else None
        )
        from_list = _addresses(_header(headers, "From"))
        values = dict(
            userId=user_id, messageId=message_id, threadId=thread_id, direction=direction,
            fromEmail=from_list[0] if from_list else None,
            toEmails=_addresses(_header(headers, "To")), ccEmails=_addresses(_header(headers, "Cc")),
            sentAt=sent_at,
        )
        with db.begin_nested():
            db.execute(insert(ArchitectureMessage).values(**values).on_conflict_do_nothing(
                constraint="uq_arch_message_user_message",
            ))
    except Exception as exc:  # noqa: BLE001 — shadow must never break the scan
        logger.warning("architecture_capture_failed", message_id=message_id, error=str(exc))
