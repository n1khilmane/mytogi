"""Person-entity resolution gate for completion detection (Ch2 & Ch3).

Hard gate that runs BEFORE the LLM classifier. A candidate (commitment, email)
pair is admitted only when the email's relevant party matches the commitment's
counterparty. Mismatch suppresses the candidate at zero cost — no Gemini call,
no model_invocations row, no event log noise.

Two ways to resolve a match (in order of preference):
  1. Direct: commitment.counterpartyEmailOrDomain matches the party's full
     email or the party's email's domain.
  2. PersonEntity: commitment's counterparty resolves through a PersonEntity
     row to the same canonical identity as the party.

SenderReplyHistory is consulted only as a weak tiebreaker — it tells us "the
user has previously corresponded with this domain" but does NOT identify a
specific individual. We never use it to confirm an identity match by itself.

This gate is intentionally permissive on the domain-match side (a commitment
to "vector labs" matches any email from anyone @vector-labs.example). That is
the spec's intent — fulfilment of "send the deck to Vector Labs" is satisfied
by sending to anyone at the company, not specifically to the person named in
the original ask.
"""
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from app.models import Commitment, PersonEntity

logger = structlog.get_logger()


def _normalize_party(party: str) -> str:
    """Lowercase + strip whitespace. Leave format (email vs domain) intact."""
    return party.strip().lower()


def _extract_domain(party: str) -> Optional[str]:
    """Pull the domain out of an email; return None if `party` is already a domain.

    Returns the original string if there's no '@' — letting callers treat that
    as a domain-only counterparty (commitment.counterpartyEmailOrDomain often
    holds just a bare domain when the spec says so)."""
    party = _normalize_party(party)
    if not party:
        return None
    if "@" in party:
        return party.rsplit("@", 1)[-1] or None
    return party


def _counterparty_matches_party_direct(
    counterparty: str,
    party_email: str,
) -> bool:
    """Direct comparison — exact email or domain-of-email matches counterparty.

    Cases this handles:
      - counterparty = "bob@acme.com", party = "bob@acme.com" → True
      - counterparty = "bob@acme.com", party = "alice@acme.com" → False
      - counterparty = "acme.com", party = "anyone@acme.com" → True
      - counterparty = "Acme.com", party = "BOB@ACME.COM" → True (case-insensitive)
    """
    cp = _normalize_party(counterparty)
    pe = _normalize_party(party_email)
    if not cp or not pe:
        return False
    # Exact match wins
    if cp == pe:
        return True
    # If counterparty is a bare domain, party's domain must equal it
    if "@" not in cp:
        return _extract_domain(pe) == cp
    # If counterparty is an email AND party is the same email → caught above.
    # If counterparty is an email and party is a different email at the same
    # domain → DO NOT match. Specific person was named at detection time.
    return False


def commitment_matches_party(
    db: Session,
    commitment: Commitment,
    party_email: str,
) -> bool:
    """True if this commitment's counterparty could be fulfilled by an email
    sent to / received from `party_email`.

    The "could be" framing is deliberate — we want recall here, since the LLM
    classifier downstream is strict. The hard gate just keeps the prompt cost
    down by skipping obviously unrelated emails.

    Sentinel commitments ("__internal__") never match an external party; their
    completion comes only via Ch1 (manual)."""
    counterparty = (commitment.counterpartyEmailOrDomain or "").strip()
    if not counterparty or counterparty.lower() == "__internal__":
        return False

    if _counterparty_matches_party_direct(counterparty, party_email):
        return True

    # PersonEntity fallback: look up the party in the user's known entities;
    # if any of that entity's known emails (in `identities.emails`) matches
    # the counterparty by direct rule, accept.
    entity = (
        db.query(PersonEntity)
        .filter(
            PersonEntity.userId == commitment.userId,
            PersonEntity.canonicalEmail == _normalize_party(party_email),
        )
        .first()
    )
    if entity is None or not entity.identities:
        return False

    known_emails = entity.identities.get("emails") if isinstance(entity.identities, dict) else None
    if not isinstance(known_emails, list):
        return False
    for known in known_emails:
        if isinstance(known, str) and _counterparty_matches_party_direct(counterparty, known):
            return True

    return False


def any_recipient_matches(
    db: Session,
    commitment: Commitment,
    recipient_emails: list[str],
) -> Optional[str]:
    """For Ch2: scan the To/Cc list and return the first match (or None).

    Returning the matched address (not just bool) lets the caller record it
    in the event log for debuggability when multiple recipients are present."""
    for r in recipient_emails:
        if commitment_matches_party(db, commitment, r):
            return r
    return None
