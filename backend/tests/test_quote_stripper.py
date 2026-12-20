"""Tests for quote_stripper.strip_quoted_lines."""

from app.services.detection.quote_stripper import strip_quoted_lines


class TestStripQuotedLines:
    def test_empty_input(self):
        assert strip_quoted_lines("") == ""

    def test_no_markers_returned_unchanged(self):
        body = "Hi Dana,\n\nCan you send the proposal by Friday?\n\nThanks,\nMe"
        assert strip_quoted_lines(body) == body.strip()

    def test_strips_gmail_reply_chain(self):
        body = (
            "Yes, that works for me.\n\n"
            "On Mon, Apr 25, 2026 at 9:14 AM, Dana <dana@acme.com> wrote:\n"
            "> Can you confirm the meeting time?\n"
            "> Thanks!"
        )
        result = strip_quoted_lines(body)
        assert result == "Yes, that works for me."
        assert "wrote:" not in result
        assert "Can you confirm" not in result

    def test_strips_outlook_original_message(self):
        body = (
            "Sounds good, will follow up tomorrow.\n\n"
            "-----Original Message-----\n"
            "From: Dana\n"
            "Subject: Re: Q3 plan\n\n"
            "Hi team — please review the attached deck."
        )
        result = strip_quoted_lines(body)
        assert result == "Sounds good, will follow up tomorrow."
        assert "Original Message" not in result
        assert "review the attached" not in result

    def test_strips_gmail_forwarded_message(self):
        body = (
            "Forwarding for your awareness.\n\n"
            "---------- Forwarded message ----------\n"
            "From: Champion <champ@acme.com>\n"
            "Hi all, the budget is approved."
        )
        result = strip_quoted_lines(body)
        assert result == "Forwarding for your awareness."
        assert "Forwarded message" not in result

    def test_strips_quoted_prefix_lines(self):
        body = (
            "Reply text.\n"
            "> Original line one\n"
            "> Original line two\n"
            "More reply text."
        )
        result = strip_quoted_lines(body)
        assert "Original line" not in result
        assert "Reply text." in result
        assert "More reply text." in result

    def test_strips_outlook_from_sent_header_block(self):
        body = (
            "OK acknowledged.\n\n"
            "From: Sender <a@b.com>\n"
            "Sent: Tuesday, April 25, 2026 9:14 AM\n"
            "To: Recipient\n"
            "Subject: Q3 plan\n\n"
            "Hi — please review."
        )
        result = strip_quoted_lines(body)
        assert result == "OK acknowledged."
        assert "Sent: Tuesday" not in result

    def test_idempotence(self):
        body = (
            "Yes, that works.\n\n"
            "On Mon, Apr 25, 2026 at 9:14 AM, Dana <dana@acme.com> wrote:\n"
            "> Can you confirm?\n"
        )
        once = strip_quoted_lines(body)
        twice = strip_quoted_lines(once)
        assert once == twice

    def test_collapses_excess_blank_lines(self):
        body = "Para one.\n\n\n\n\nPara two."
        result = strip_quoted_lines(body)
        assert result == "Para one.\n\nPara two."

    def test_handles_mixed_forward_inside_reply(self):
        # Reply chain with a forward after — strip at the FIRST marker (the reply)
        body = (
            "My response.\n\n"
            "On Apr 25, 2026 at 9:14 AM, Foo <foo@bar.com> wrote:\n"
            "> Some text\n"
            "> ---------- Forwarded message ----------\n"
            "> Earlier content"
        )
        result = strip_quoted_lines(body)
        assert result == "My response."
