"""Tests for the Ch2/Ch3 person-entity hard gate.

The gate runs BEFORE the LLM, so its correctness directly controls Gemini
cost — false-positives turn into wasted classifier calls, false-negatives
make completion detection silently miss valid candidates.
"""
from unittest.mock import MagicMock
from uuid import uuid4

from app.services.detection.completion_gate import (
    _counterparty_matches_party_direct,
    _extract_domain,
    any_recipient_matches,
    commitment_matches_party,
)


class TestExtractDomain:
    def test_email_pulls_domain(self):
        assert _extract_domain("bob@acme.com") == "acme.com"

    def test_bare_domain_passes_through(self):
        assert _extract_domain("acme.com") == "acme.com"

    def test_case_normalized(self):
        assert _extract_domain("BOB@ACME.COM") == "acme.com"

    def test_empty_returns_none(self):
        assert _extract_domain("") is None


class TestCounterpartyMatchesPartyDirect:
    def test_exact_email_match(self):
        assert _counterparty_matches_party_direct("bob@acme.com", "bob@acme.com")

    def test_case_insensitive_email(self):
        assert _counterparty_matches_party_direct("Bob@Acme.com", "BOB@acme.COM")

    def test_different_email_same_domain_no_match(self):
        # Spec: if counterparty was a specific email, only that exact email counts.
        # Sending to a different person at the same company is not fulfillment.
        assert not _counterparty_matches_party_direct("bob@acme.com", "alice@acme.com")

    def test_domain_counterparty_matches_any_user_at_domain(self):
        # Spec: when commitment counterparty is a bare domain, any email at
        # that domain counts as a match.
        assert _counterparty_matches_party_direct("acme.com", "anyone@acme.com")

    def test_domain_counterparty_no_match_other_domain(self):
        assert not _counterparty_matches_party_direct("acme.com", "bob@elsewhere.com")

    def test_empty_inputs_no_match(self):
        assert not _counterparty_matches_party_direct("", "bob@acme.com")
        assert not _counterparty_matches_party_direct("acme.com", "")


def _make_commitment(
    counterparty: str = "bob@acme.com",
    user_id=None,
) -> MagicMock:
    """Lightweight Commitment stand-in for gate tests — only fields the gate
    touches are populated. Avoids needing a real DB row."""
    c = MagicMock()
    c.counterpartyEmailOrDomain = counterparty
    c.userId = user_id or uuid4()
    return c


class TestCommitmentMatchesParty:
    def test_direct_match(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        assert commitment_matches_party(db, c, "bob@acme.com")
        # No DB query needed for direct match — short-circuits.
        db.query.assert_not_called()

    def test_sentinel_never_matches(self):
        db = MagicMock()
        c = _make_commitment("__internal__")
        assert not commitment_matches_party(db, c, "bob@acme.com")
        db.query.assert_not_called()

    def test_empty_counterparty_never_matches(self):
        db = MagicMock()
        c = _make_commitment("")
        assert not commitment_matches_party(db, c, "bob@acme.com")

    def test_falls_back_to_person_entity(self):
        # Commitment counterparty is bob@acme.com. Email is from bob.j@gmail.com.
        # PersonEntity says these are the same person → should match.
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        entity = MagicMock()
        entity.identities = {"emails": ["bob.j@gmail.com", "bob@acme.com"]}
        db.query.return_value.filter.return_value.first.return_value = entity
        assert commitment_matches_party(db, c, "bob.j@gmail.com")

    def test_person_entity_with_unrelated_emails_no_match(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        entity = MagicMock()
        entity.identities = {"emails": ["bob.j@gmail.com", "bj@other.com"]}
        db.query.return_value.filter.return_value.first.return_value = entity
        assert not commitment_matches_party(db, c, "bob.j@gmail.com")

    def test_person_entity_missing_identities_no_match(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        entity = MagicMock()
        entity.identities = None
        db.query.return_value.filter.return_value.first.return_value = entity
        assert not commitment_matches_party(db, c, "bob.j@gmail.com")

    def test_person_entity_not_found_no_match(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        db.query.return_value.filter.return_value.first.return_value = None
        assert not commitment_matches_party(db, c, "bob.j@gmail.com")


class TestAnyRecipientMatches:
    def test_returns_first_match(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        # alice doesn't match; bob does; carol wouldn't be reached.
        match = any_recipient_matches(db, c, [
            "alice@elsewhere.com", "bob@acme.com", "carol@acme.com",
        ])
        assert match == "bob@acme.com"

    def test_no_match_returns_none(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        match = any_recipient_matches(db, c, [
            "alice@elsewhere.com", "carol@other.com",
        ])
        assert match is None

    def test_empty_recipients_none(self):
        db = MagicMock()
        c = _make_commitment("bob@acme.com")
        assert any_recipient_matches(db, c, []) is None

