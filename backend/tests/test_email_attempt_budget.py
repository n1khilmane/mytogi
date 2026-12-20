"""Per-message Gemini attempt budget in the Gmail scan loops.

Sep 22-23 2026: one sent forward whose persist step kept failing on an FK error was
re-detected every 30 s for 12 h (1437 billed calls) because the sent loop only rolled
back. The budget is counted BEFORE the first LLM call, so crashes count too, and past
it the message is recorded as processed without another Gemini call.
"""
from unittest.mock import MagicMock

from app.services.gmail import gmail as g


class TestAttemptBudget:
    def test_counts_attempts_and_trips_past_the_max(self):
        r = MagicMock()
        r.incr.side_effect = [1, 2, 3, 4]
        seen = [g._llm_budget_exhausted(r, "u1", "m1") for _ in range(4)]
        assert g._MAX_EMAIL_ATTEMPTS == 3
        assert seen == [(1, False), (2, False), (3, False), (4, True)]
        r.expire.assert_called_with("togi:email_attempt:u1:m1", g._ATTEMPT_KEY_TTL_SECONDS)

    def test_redis_down_fails_open(self):
        r = MagicMock()
        r.incr.side_effect = RuntimeError("redis down")
        assert g._llm_budget_exhausted(r, "u1", "m1") == (0, False)

    def test_mark_processed_records_the_message_and_clears_the_key(self):
        db, r = MagicMock(), MagicMock()
        g._mark_processed_without_llm(
            db, r, user_id="u1", message_id="m1", subject="Fwd: Latest Intelligence",
            from_address="mpg@acme.com", thread_id="t1", kind="sent", attempts=4,
        )
        row = db.add.call_args.args[0]
        assert isinstance(row, g.EmailProcessed)
        assert (row.emailId, row.kind, row.actionItemsExtracted, row.subject, row.threadId) == (
            "m1", "sent", 0, "Fwd: Latest Intelligence", "t1")
        db.commit.assert_called_once()
        r.delete.assert_called_once_with("togi:email_attempt:u1:m1")

    def test_missing_headers_still_produce_a_valid_row(self):
        db, r = MagicMock(), MagicMock()
        g._mark_processed_without_llm(
            db, r, user_id="u1", message_id="m1", subject=None, from_address=None,
            thread_id=None, kind="inbox", attempts=4,
        )
        row = db.add.call_args.args[0]
        assert (row.subject, row.from_, row.kind) == ("", "", "inbox")

    def test_mark_processed_rolls_back_when_the_insert_fails(self):
        db, r = MagicMock(), MagicMock()
        db.commit.side_effect = RuntimeError("fk")
        g._mark_processed_without_llm(
            db, r, user_id="u1", message_id="m1", subject="", from_address="",
            thread_id=None, kind="inbox", attempts=4,
        )
        db.rollback.assert_called_once()
        r.delete.assert_not_called()
