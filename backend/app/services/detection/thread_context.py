"""Fetch the immediately-prior message in a Gmail thread.

Used by the email scan loop to inject the message-being-replied-to as
context into the commitment-detector prompt. Solves the "yes, that works"
problem where the LLM detects a reply but has no idea what the question was.
"""
from __future__ import annotations

from typing import Any, Optional

import structlog

from app.services.detection.quote_stripper import strip_quoted_lines

logger = structlog.get_logger()


def _format_internal_date(internal_date_ms: str | int | None) -> str:
    """Best-effort YYYY-MM-DD string from Gmail's internalDate (ms epoch)."""
    if internal_date_ms is None:
        return ""
    try:
        from datetime import datetime, timezone
        ms = int(internal_date_ms)
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return ""


def _extract_sender_from_headers(headers: list[dict]) -> str:
    """Return the From header value, stripping email-only formatting if needed."""
    for h in headers:
        if h.get("name", "").lower() == "from":
            return (h.get("value") or "").strip()
    return "unknown"


def _select_prior_message(messages: list[dict], current_message_id: str) -> Optional[dict]:
    """Pick the message with the largest internalDate strictly less than current's.

    Falls back to the message immediately before `current_message_id` in the
    list when internalDate values are missing or equal.
    """
    if not messages:
        return None

    # Index of the current message in the thread
    current_idx = None
    for i, msg in enumerate(messages):
        if msg.get("id") == current_message_id:
            current_idx = i
            break

    if current_idx is None or current_idx == 0:
        return None

    # Prefer the message with the largest internalDate < current's internalDate.
    current_date = messages[current_idx].get("internalDate")
    candidates = [m for m in messages[:current_idx] if m.get("id") != current_message_id]
    if not candidates:
        return None

    if current_date:
        try:
            cutoff = int(current_date)
            earlier = [m for m in candidates if int(m.get("internalDate", 0)) < cutoff]
            if earlier:
                earlier.sort(key=lambda m: int(m.get("internalDate", 0)), reverse=True)
                return earlier[0]
        except (ValueError, TypeError):
            pass

    # Fallback: most recent message before the current one in array order
    return candidates[-1]


async def fetch_prior_turn(
    gmail_service: Any,
    thread_id: str,
    current_message_id: str,
    max_chars: int = 1500,
) -> Optional[str]:
    """Return a formatted "From X, YYYY-MM-DD:\\n<body>" string for the
    message immediately preceding `current_message_id` in `thread_id`.

    Returns None when:
      - The thread has only the current message
      - Gmail API errors out (caught + logged; never raises)
      - The body cannot be extracted

    Body is quote-stripped and truncated to `max_chars` from the start.
    """
    if not thread_id or not current_message_id:
        return None

    try:
        thread = gmail_service.users().threads().get(
            userId="me",
            id=thread_id,
            format="full",
        ).execute()
    except Exception as e:
        logger.warning(
            "fetch_prior_turn_thread_get_failed",
            thread_id=thread_id,
            error=str(e),
        )
        return None

    messages = thread.get("messages") or []
    prior = _select_prior_message(messages, current_message_id)
    if prior is None:
        return None

    # Extract body — reuse the gmail.py helper to avoid duplication
    try:
        # Imported lazily to avoid circular import (gmail.py imports from this module)
        from app.services.gmail.gmail import _extract_email_body
        body = _extract_email_body(prior)
    except Exception as e:
        logger.warning(
            "fetch_prior_turn_body_extract_failed",
            thread_id=thread_id,
            prior_message_id=prior.get("id"),
            error=str(e),
        )
        return None

    if not body or not body.strip():
        return None

    cleaned = strip_quoted_lines(body)
    if not cleaned:
        return None

    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + "…"

    headers = prior.get("payload", {}).get("headers", [])
    sender = _extract_sender_from_headers(headers)
    date_str = _format_internal_date(prior.get("internalDate"))

    header_line = f"From {sender}"
    if date_str:
        header_line += f", {date_str}"

    return f"{header_line}:\n{cleaned}"
