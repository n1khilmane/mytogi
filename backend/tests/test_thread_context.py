"""Tests for thread_context.fetch_prior_turn — mocks the Gmail service."""
import base64
from unittest.mock import MagicMock

import pytest

from app.services.detection.thread_context import (
    _select_prior_message,
    fetch_prior_turn,
)


def _b64_body(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def _make_message(
    msg_id: str,
    *,
    internal_date_ms: int,
    sender: str = "Dana <dana@acme.com>",
    body_text: str = "",
) -> dict:
    return {
        "id": msg_id,
        "internalDate": str(internal_date_ms),
        "payload": {
            "mimeType": "text/plain",
            "headers": [
                {"name": "From", "value": sender},
                {"name": "Date", "value": "Mon, 25 Apr 2026 09:14:00 +0000"},
            ],
            "body": {"data": _b64_body(body_text)},
        },
    }


def _make_gmail_mock(thread_payload: dict) -> MagicMock:
    """Return a mock service whose users().threads().get(...).execute() yields thread_payload."""
    mock = MagicMock()
    mock.users.return_value.threads.return_value.get.return_value.execute.return_value = thread_payload
    return mock


# ============================================================================
# _select_prior_message
# ============================================================================

class TestSelectPriorMessage:
    def test_empty_messages(self):
        assert _select_prior_message([], "abc") is None

    def test_current_is_only_message(self):
        msgs = [_make_message("msg1", internal_date_ms=1000)]
        assert _select_prior_message(msgs, "msg1") is None

    def test_returns_earlier_message(self):
        msgs = [
            _make_message("msg1", internal_date_ms=1000),
            _make_message("msg2", internal_date_ms=2000),
            _make_message("msg3", internal_date_ms=3000),
        ]
        result = _select_prior_message(msgs, "msg3")
        assert result is not None
        assert result["id"] == "msg2"

    def test_picks_most_recent_before_current(self):
        msgs = [
            _make_message("a", internal_date_ms=1000),
            _make_message("b", internal_date_ms=2000),
            _make_message("c", internal_date_ms=3000),
            _make_message("d", internal_date_ms=4000),
        ]
        # current is "c"; should return "b"
        result = _select_prior_message(msgs, "c")
        assert result["id"] == "b"

    def test_current_message_id_not_in_thread(self):
        msgs = [_make_message("msg1", internal_date_ms=1000)]
        assert _select_prior_message(msgs, "unknown") is None


# ============================================================================
# fetch_prior_turn
# ============================================================================

class TestFetchPriorTurn:
    @pytest.mark.asyncio
    async def test_returns_none_when_only_current_message(self):
        thread = {"messages": [_make_message("msg1", internal_date_ms=1000, body_text="Hi")]}
        gmail = _make_gmail_mock(thread)
        result = await fetch_prior_turn(gmail, "thread1", "msg1")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_formatted_prior_turn(self):
        thread = {
            "messages": [
                _make_message(
                    "earlier",
                    internal_date_ms=1000,
                    sender="Dana <dana@acme.com>",
                    body_text="Can you confirm the meeting time?",
                ),
                _make_message("current", internal_date_ms=2000, body_text="Yes."),
            ]
        }
        gmail = _make_gmail_mock(thread)
        result = await fetch_prior_turn(gmail, "thread1", "current")
        assert result is not None
        assert "Dana <dana@acme.com>" in result
        assert "Can you confirm the meeting time?" in result
        assert result.startswith("From ")

    @pytest.mark.asyncio
    async def test_strips_quoted_text_from_prior_body(self):
        prior_body = (
            "Can you confirm?\n\n"
            "On Sun, Apr 24, 2026 at 9:00 AM, X <x@y.com> wrote:\n"
            "> earlier content"
        )
        thread = {
            "messages": [
                _make_message("earlier", internal_date_ms=1000, body_text=prior_body),
                _make_message("current", internal_date_ms=2000, body_text="Yes."),
            ]
        }
        gmail = _make_gmail_mock(thread)
        result = await fetch_prior_turn(gmail, "thread1", "current")
        assert result is not None
        assert "Can you confirm?" in result
        assert "wrote:" not in result
        assert "earlier content" not in result

    @pytest.mark.asyncio
    async def test_truncates_at_max_chars(self):
        long_body = "x" * 5000
        thread = {
            "messages": [
                _make_message("earlier", internal_date_ms=1000, body_text=long_body),
                _make_message("current", internal_date_ms=2000, body_text="Yes."),
            ]
        }
        gmail = _make_gmail_mock(thread)
        result = await fetch_prior_turn(gmail, "thread1", "current", max_chars=200)
        assert result is not None
        # Header line + 200 chars + "…" + small overhead — well under 500
        assert len(result) < 500
        assert result.endswith("…")

    @pytest.mark.asyncio
    async def test_returns_none_on_gmail_error(self):
        gmail = MagicMock()
        gmail.users.return_value.threads.return_value.get.return_value.execute.side_effect = Exception("API down")
        result = await fetch_prior_turn(gmail, "thread1", "current")
        assert result is None

    @pytest.mark.asyncio
    async def test_empty_inputs_return_none(self):
        gmail = _make_gmail_mock({"messages": []})
        assert await fetch_prior_turn(gmail, "", "msg") is None
        assert await fetch_prior_turn(gmail, "thread", "") is None

    @pytest.mark.asyncio
    async def test_empty_body_returns_none(self):
        thread = {
            "messages": [
                _make_message("earlier", internal_date_ms=1000, body_text=""),
                _make_message("current", internal_date_ms=2000, body_text="Yes."),
            ]
        }
        gmail = _make_gmail_mock(thread)
        result = await fetch_prior_turn(gmail, "thread1", "current")
        assert result is None
