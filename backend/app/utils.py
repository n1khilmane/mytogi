"""Utility functions."""
import re
from typing import Any, Dict

import structlog

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _mask_email(match: "re.Match[str]") -> str:
    local, _, domain = match.group(0).rpartition("@")
    return f"{local[:1]}***@{domain}"


def _mask_value(value):
    if isinstance(value, str):
        return _EMAIL_RE.sub(_mask_email, value) if "@" in value else value  # cheap skip
    if isinstance(value, dict):
        return {k: _mask_value(v) for k, v in value.items()}
    if type(value) in (list, tuple):  # not subclasses: a namedtuple has a different ctor
        return type(value)(_mask_value(v) for v in value)
    return value


def mask_emails(logger, method_name, event_dict):
    """structlog processor (SEC-21): mask email addresses in every event value
    (`jane@acme.com` -> `j***@acme.com`), including the event text and exception strings.
    Log ids, not addresses; this is the safety net for what slips through."""
    return {k: _mask_value(v) for k, v in event_dict.items()}


# Configure structured logging
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        mask_emails,  # last before rendering, so it sees exception text too
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger()


def get_logger():
    """Get configured logger instance."""
    return logger


def normalize_gmail_id(gmail_id: str) -> str:
    """Convert a Gmail contextual ID (decimal, possibly 'prefix:'-wrapped) to the
    internal hex form used as Commitment.sourceId / sourceThreadId.

    Gmail's contextual add-on / InboxSDK hands IDs as decimal (sometimes prefixed,
    e.g. 'thread-f:177...'); the Gmail API + our scan pipeline store the hex form.
    Strip any prefix before the first ':', then decimal→hex. Already-hex ids (int()
    fails) pass through unchanged. Mirrors the client-side normalizeThreadId (BigInt).
    Shared by routes/gmail.py, routes/commitments.py, routes/counterparty_closure.py
    so manual-add writes and closure reads match detected commitments.
    """
    if not gmail_id:
        return gmail_id
    normalized = gmail_id
    if ':' in normalized:
        normalized = normalized.split(':', 1)[1]
    try:
        return hex(int(normalized))[2:]
    except (ValueError, TypeError):
        return normalized


def serialize_model(obj: Any) -> Dict:
    """
    Serialize SQLAlchemy model to dictionary.

    Args:
        obj: SQLAlchemy model instance

    Returns:
        Dictionary representation
    """
    if hasattr(obj, "__table__"):
        return {
            column.name: getattr(obj, column.name)
            for column in obj.__table__.columns
        }
    return {}


def extract_email_address(value: str) -> str:
    """Bare, lowercased address from a From/To header value ('Name <a@b.c>' or 'a@b.c')."""
    import re
    if not value:
        return ""
    m = re.search(r"<([^>]+)>", value)
    return (m.group(1) if m else value).strip().lower()
