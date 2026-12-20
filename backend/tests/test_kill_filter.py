"""Tests for the kill filter (Pass 1 of commitment detection)."""
import pytest

from app.services.detection.kill_filter import apply_kill_filter


class TestRule1g_UserIgnoreList:
    """Rule 1g: User-ignored sender/domain."""

    def test_ignored_email_exact_match(self):
        result = apply_kill_filter(
            subject="Hi there",
            from_address="spam@vendor.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Buy our product!",
            user_ignore_list=["spam@vendor.com"],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1g"

    def test_ignored_domain_match(self):
        result = apply_kill_filter(
            subject="Newsletter",
            from_address="anyone@spamcorp.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Content",
            user_ignore_list=["spamcorp.com"],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1g"

    def test_not_in_ignore_list(self):
        result = apply_kill_filter(
            subject="Important deal",
            from_address="prospect@acme.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Let's discuss pricing",
            user_ignore_list=["spamcorp.com"],
            user_domain="mycompany.com",
        )
        assert result.killed is False

    def test_empty_ignore_list(self):
        result = apply_kill_filter(
            subject="Hello",
            from_address="anyone@anywhere.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Hi",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False


class TestRule1m_CalendarInvite:
    """Rule 1m: Calendar-machine emails (invitation/RSVP/update/cancel) — killed,
    indexed as context. The meetings pipeline covers the underlying event."""

    KILL_SUBJECTS = [
        "Invitation: Sync: PCX licensed features @ Mon Aug 31, 2026 7am (Jordan Hale)",
        "Updated invitation: SI Global Dashboard Progress Review @ Mon Sep 21, 2026",
        "Updated invitation with note: TH - Tess - interview questions @ Thu Sep 3",
        "Accepted: Lumen Academy – September 10",
        "Declined: Weekly sync",
        "Tentatively accepted: Budget review",
        "Canceled event: Old sync",
        "Cancelled event: Old sync",
        "New event: Kickoff",
    ]

    KEEP_SUBJECTS = [
        "Re: Invitation to Participate in Bidding Process",   # not a calendar prefix
        "Meeting invitation follow-up",                        # prefix not at start
        "Lumen Academy – September 10",
        "Fwd: Updated invitation: something",                  # forwarded by a human
    ]

    def test_calendar_subjects_killed(self):
        for subj in self.KILL_SUBJECTS:
            result = apply_kill_filter(
                subject=subj,
                from_address="rafael.costa@mycompany.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="You have been invited to the following event.",
                user_ignore_list=[],
                user_domain="mycompany.com",
            )
            assert result.killed is True, f"expected kill: {subj!r}"
            assert result.rule == "1m"
            assert result.index_as_context is True

    def test_non_calendar_subjects_survive(self):
        for subj in self.KEEP_SUBJECTS:
            result = apply_kill_filter(
                subject=subj,
                from_address="colleague@mycompany.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Please prepare the deck before Monday.",
                user_ignore_list=[],
                user_domain="mycompany.com",
            )
            assert result.rule != "1m", f"expected no 1m kill: {subj!r}"


class TestRule1a_Unsubscribe:
    """Rule 1a: Unsubscribe link + external domain."""

    def test_list_unsubscribe_header_external(self):
        result = apply_kill_filter(
            subject="Weekly digest",
            from_address="news@external.com",
            headers={"List-Unsubscribe": "<mailto:unsub@external.com>"},
            recipients=["me@mycompany.com"],
            body="This week's news...",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1a"

    def test_unsubscribe_link_in_body_external(self):
        result = apply_kill_filter(
            subject="Promo",
            from_address="marketing@vendor.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Great deals! Click here to unsubscribe.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1a"

    def test_unsubscribe_internal_domain_passes(self):
        result = apply_kill_filter(
            subject="Company newsletter",
            from_address="hr@mycompany.com",
            headers={"List-Unsubscribe": "<mailto:unsub@mycompany.com>"},
            recipients=["me@mycompany.com"],
            body="Team updates",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False


class TestRule1b_MarketingHeaders:
    """Rule 1b: Marketing platform header fingerprints."""

    def test_sendgrid_header(self):
        result = apply_kill_filter(
            subject="New features",
            from_address="updates@saas.com",
            headers={"X-SG-EID": "abc123"},
            recipients=["me@mycompany.com"],
            body="Check out our new features",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1b"

    def test_mailchimp_header(self):
        result = apply_kill_filter(
            subject="Campaign",
            from_address="news@vendor.com",
            headers={"X-MC-User": "user123"},
            recipients=["me@mycompany.com"],
            body="Content",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1b"

    def test_precedence_bulk(self):
        result = apply_kill_filter(
            subject="Announcement",
            from_address="info@vendor.com",
            headers={"Precedence": "bulk"},
            recipients=["me@mycompany.com"],
            body="Announcement text",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1b"

    def test_x_mailer_mailchimp(self):
        result = apply_kill_filter(
            subject="Newsletter",
            from_address="team@startup.com",
            headers={"X-Mailer": "Mailchimp Transactional"},
            recipients=["me@mycompany.com"],
            body="Content",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1b"

    def test_normal_headers_pass(self):
        result = apply_kill_filter(
            subject="Meeting follow-up",
            from_address="sarah@acme.com",
            headers={"Content-Type": "text/plain"},
            recipients=["me@mycompany.com"],
            body="Thanks for the call today",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False


class TestRule1c_BulkSend:
    """Rule 1c: 50+ recipients + external sender."""

    def test_bulk_external(self):
        recipients = [f"user{i}@various.com" for i in range(60)]
        result = apply_kill_filter(
            subject="All hands",
            from_address="admin@external.com",
            headers={},
            recipients=recipients,
            body="Quarterly update",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1c"

    def test_bulk_internal_passes(self):
        recipients = [f"user{i}@mycompany.com" for i in range(60)]
        result = apply_kill_filter(
            subject="All hands",
            from_address="ceo@mycompany.com",
            headers={},
            recipients=recipients,
            body="Quarterly update",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False

    def test_small_group_passes(self):
        result = apply_kill_filter(
            subject="Project update",
            from_address="lead@external.com",
            headers={},
            recipients=["me@mycompany.com", "other@mycompany.com"],
            body="Here's the update",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False


class TestRule1d1e_AutomatedNotifications:
    """Rules 1d/1e: Automated notifications."""

    def test_noreply_without_action_killed(self):
        """1d: Automated without deadline/action → KILL."""
        result = apply_kill_filter(
            subject="Build #1234 passed",
            from_address="noreply@github.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Your CI build passed successfully.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1d"
        assert result.index_as_context is True

    def test_noreply_with_action_proceeds(self):
        """1e: Automated WITH deadline/action → PROCEED."""
        result = apply_kill_filter(
            subject="Action required: Review pending",
            from_address="noreply@docusign.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Please review and approve the contract by Friday.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False

    def test_auto_submitted_header_without_action(self):
        result = apply_kill_filter(
            subject="Out of office",
            from_address="colleague@partner.com",
            headers={"Auto-Submitted": "auto-replied"},
            recipients=["me@mycompany.com"],
            body="I'm currently out of the office.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1d"

    def test_notification_prefix_with_deadline_proceeds(self):
        result = apply_kill_filter(
            subject="Expense report deadline",
            from_address="notifications@expensify.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Please submit your expense report by EOD tomorrow.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False

    def test_do_not_reply_with_urgent(self):
        result = apply_kill_filter(
            subject="Urgent: Security alert",
            from_address="do-not-reply@security.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Urgent action required. Please respond ASAP.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False


class TestRulePriority:
    """Rules execute in order; first match wins."""

    def test_ignored_sender_beats_unsubscribe(self):
        """1g fires before 1a."""
        result = apply_kill_filter(
            subject="Newsletter",
            from_address="news@vendor.com",
            headers={"List-Unsubscribe": "<mailto:unsub@vendor.com>"},
            recipients=["me@mycompany.com"],
            body="Click to unsubscribe",
            user_ignore_list=["news@vendor.com"],
            user_domain="mycompany.com",
        )
        assert result.rule == "1g"

    def test_legitimate_email_survives_all_rules(self):
        result = apply_kill_filter(
            subject="Re: Proposal for Q2",
            from_address="Sarah Chen <sarah@acme.com>",
            headers={"Content-Type": "text/plain", "Message-ID": "<abc@acme.com>"},
            recipients=["me@mycompany.com", "boss@mycompany.com"],
            body="Thanks for the proposal. Can you send the updated pricing by Friday?",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False

    def test_display_name_email_parsing(self):
        """From address with display name should still extract domain correctly."""
        result = apply_kill_filter(
            subject="Follow-up",
            from_address="John Doe <john@acme.com>",
            headers={},
            recipients=["me@mycompany.com"],
            body="Just checking in.",
            user_ignore_list=["acme.com"],
            user_domain="mycompany.com",
        )
        assert result.killed is True
        assert result.rule == "1g"


# ============================================================================
# v2.2 Detection Fixes — Rules 1h (sender reputation) and 1i (cold outreach)
# ============================================================================

import uuid as _uuid_mod  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402


def _make_chain(first_value):
    """Build a query-chain mock where filter/join/order_by all return self,
    and .first() returns the given value. Handles arbitrary chain depths."""
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.join.return_value = chain
    chain.order_by.return_value = chain
    chain.first.return_value = first_value
    return chain


def _mock_db_unknown_sender():
    """Build a db mock where every chained query returns None — sender is
    unknown, no spam feedback exists for the email/domain."""
    db = MagicMock()
    db.query.return_value = _make_chain(None)
    return db


def _mock_db_known_sender_in_history():
    """SuggestionFeedback miss → SenderReplyHistory HIT.

    Call order inside `_is_known_sender_domain`:
      1. _domain_has_spam_feedback → miss
      2. _domain_in_reply_history → HIT (returns True; HubSpot never queried)
    Rule 1z (`_email_has_spam_feedback`) is bypassed in these tests because
    no gmail_message_id / thread_id is passed.
    """
    db = MagicMock()
    misses = _make_chain(None)
    history_hits = _make_chain(("found-id",))
    db.query.side_effect = [misses, history_hits]
    return db


def _mock_db_known_in_contacts_only():
    """SuggestionFeedback / SenderReplyHistory miss; legacy Contact mirror had
    a hit. After v2.3 Change E the Contact mirror is no longer consulted by
    Rule 1h. Mock returns only the two queries the new path makes so we end
    up at HubSpot (which the test patches to False) → 1h fires.
    """
    db = MagicMock()
    misses = _make_chain(None)
    db.query.side_effect = [misses, misses]
    return db


def _mock_db_spam_feedback_on_email():
    """Every query returns a hit. Used to verify Rule 1z fires when the email's
    `gmail_message_id` matches a SuggestionFeedback row."""
    db = MagicMock()
    db.query.return_value = _make_chain(("spam-fb-id",))
    return db


def _mock_db_spam_feedback_on_domain():
    """First query (_domain_has_spam_feedback) HIT → domain forced UNKNOWN."""
    db = MagicMock()
    domain_hit = _make_chain(("spam-fb-id",))
    db.query.return_value = domain_hit
    return db


@pytest.fixture(autouse=True)
def _enable_v22_flag(monkeypatch):
    """Force ENABLE_DETECTION_V22_FIXES on for the 1h/1i test classes."""
    from app.config import settings as app_settings
    monkeypatch.setattr(app_settings, "ENABLE_DETECTION_V22_FIXES", True, raising=False)
    # Drop the HubSpot lookup cache so each test starts clean.
    from app.services.integrations import hubspot_contacts
    hubspot_contacts.clear_cache()
    yield


class TestRule1h_SenderReputation:
    """Rule 1h: unknown sender domain → KILL (no reply history, no CRM match)."""

    def test_unknown_sender_no_history_no_contact_killed(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Following up on our last call",
                from_address="alex@coldsender.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Hi there, just wanted to touch base.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1h"

    def test_known_domain_in_history_passes(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_known_sender_in_history()
        result = apply_kill_filter(
            subject="Re: pricing",
            from_address="ana@partner.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="See attached spreadsheet.",
            user_ignore_list=[],
            user_domain="mycompany.com",
            db=db,
            user_id=user_id,
            hubspot_api_key=None,
        )
        assert result.killed is False

    def test_local_contact_no_longer_grants_known_status(self):
        """v2.3 Change E: Contact mirror is intentionally NOT consulted by Rule 1h.

        Previously (v2.2), a row in `contacts` for the sender's domain would mark
        the sender as "known" and pass Rule 1h. That was the self-fulfilling
        allow-list bug — `get_or_create_contact` runs BEFORE the kill filter on
        every inbound email, so the Contact table is polluted by spam senders.

        Now: presence in Contacts alone does NOT grant known status. Only
        outbound reply history or HubSpot CRM match counts.
        """
        user_id = _uuid_mod.uuid4()
        db = _mock_db_known_in_contacts_only()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Q3 numbers",  # neutral subject — won't trip 1j
                from_address="new@partner.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Sending over the figures.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1h"

    def test_known_via_hubspot_passes(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=True,
        ):
            result = apply_kill_filter(
                subject="Touching base",
                from_address="lead@crmonly.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Hello.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key="hs_test_key",
            )
        assert result.killed is False

    def test_internal_sender_never_killed_by_1h(self):
        """Mail from user_domain skips the 1h/1i pair entirely."""
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        result = apply_kill_filter(
            subject="Internal status",
            from_address="coworker@mycompany.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Heads up about the deploy.",
            user_ignore_list=[],
            user_domain="mycompany.com",
            db=db,
            user_id=user_id,
            hubspot_api_key=None,
        )
        assert result.killed is False

    def test_legacy_caller_without_db_skips_1h(self):
        """Old call sites that don't pass db must still work (flag-on or off)."""
        result = apply_kill_filter(
            subject="Just checking in",
            from_address="alex@coldsender.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Hi.",
            user_ignore_list=[],
            user_domain="mycompany.com",
        )
        assert result.killed is False


class TestRule1i_ColdOutreachPattern:
    """Rule 1i: unknown domain + cold-outreach phrase → KILL (fires before 1h)."""

    def test_cold_phrase_with_unknown_sender_killed_as_1i(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Quick intro",
                from_address="alex@unknowncorp.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Hi, I came across your LinkedIn profile and wanted to reach out.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1i"

    def test_cold_phrase_known_sender_not_killed(self):
        """Phrase present but domain is known → don't kill."""
        user_id = _uuid_mod.uuid4()
        db = _mock_db_known_sender_in_history()
        result = apply_kill_filter(
            subject="Catch up",
            from_address="ana@partner.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="I came across your slide deck and had a quick thought.",
            user_ignore_list=[],
            user_domain="mycompany.com",
            db=db,
            user_id=user_id,
            hubspot_api_key=None,
        )
        assert result.killed is False

    def test_unknown_without_cold_phrase_falls_to_1h(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Q3 numbers",
                from_address="alex@unknowncorp.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Sending over the figures you asked for.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1h"  # cold phrase absent → 1h fires


# ============================================================================
# v2.3 Detection Fixes — Rules 1j (cold subjects), 1k (template leaks),
# 1z (user-flagged spam hard kill), and the spam-feedback domain override.
# ============================================================================


class TestRule1j_ColdSubjectPattern:
    """Rule 1j: cold-outbound subject patterns from unknown domains."""

    def test_fake_reply_with_company_name_killed(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Re: Jordan, Lumen Instruments",
                from_address="stephen@coldsender.shop",
                headers={},
                recipients=["jordan@lumen-instruments.example"],
                body="Just checking in on my last email.",
                user_ignore_list=[],
                user_domain="lumen-instruments.example",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1j"

    def test_fifteen_min_chat_subject_killed(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="15 min chat next week?",
                from_address="rep@unknownvendor.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Would love to show you our product.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1j"


class TestRule1k_TemplateLeak:
    """Rule 1k: merge-tag placeholders leaked from outreach tooling."""

    def test_unfilled_merge_tag_killed(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_unknown_sender()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Following up",  # not a 1j pattern
                from_address="rep@somevendor.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Hi {{first_name}}, I wanted to share something with you.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1k"


class TestRule1z_UserFlaggedSpamHardKill:
    """Rule 1z: re-detection / re-scan of a message previously flagged as spam.

    Fires regardless of any other rule — feedback short-circuits the pipeline.
    """

    def test_message_with_prior_spam_feedback_killed(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_spam_feedback_on_email()
        result = apply_kill_filter(
            subject="Re: Following up",
            from_address="ana@partner.com",  # would normally pass
            headers={},
            recipients=["me@mycompany.com"],
            body="Reply expected to my last email.",
            user_ignore_list=[],
            user_domain="mycompany.com",
            db=db,
            user_id=user_id,
            hubspot_api_key=None,
            gmail_message_id="msg-known-spam-abc",
            thread_id="thread-abc",
        )
        assert result.killed is True
        assert result.rule == "1z"

    def test_no_message_id_no_spam_check(self):
        """When gmail_message_id and thread_id are both None, 1z is skipped."""
        user_id = _uuid_mod.uuid4()
        db = _mock_db_spam_feedback_on_email()
        # Without ids, 1z's pre-check returns early without querying.
        result = apply_kill_filter(
            subject="Re: Project status",
            from_address="ana@partner.com",
            headers={},
            recipients=["me@mycompany.com"],
            body="Replying to your earlier note.",
            user_ignore_list=[],
            user_domain="mycompany.com",
            db=db,
            user_id=user_id,
            hubspot_api_key=None,
            # gmail_message_id and thread_id omitted on purpose
        )
        # First query in the mock would fire for the 1h known-check chain; the
        # mock's first() returns ("spam-fb-id",) so the domain check sees it as
        # spam-feedback → unknown. With no body phrases/subject patterns to trip
        # 1i/1j/1k, this falls to 1h.
        assert result.killed is True
        assert result.rule == "1h"


class TestSpamFeedbackDomainOverride:
    """A.3: even if reply history says domain is known, a prior spam-feedback
    row on that domain forces it back to UNKNOWN for Rule 1h evaluation."""

    def test_known_history_overridden_by_spam_feedback(self):
        user_id = _uuid_mod.uuid4()
        db = _mock_db_spam_feedback_on_domain()
        with patch(
            "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
            return_value=False,
        ):
            result = apply_kill_filter(
                subject="Q3 numbers",  # neutral
                from_address="rep@oncespammed.com",
                headers={},
                recipients=["me@mycompany.com"],
                body="Sending over the figures.",
                user_ignore_list=[],
                user_domain="mycompany.com",
                db=db,
                user_id=user_id,
                hubspot_api_key=None,
            )
        assert result.killed is True
        assert result.rule == "1h"
