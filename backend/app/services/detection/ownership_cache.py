"""WOO Gate C ownership — the per-card verdict + the per-counterparty cache slots on
Context.responsibilityAssessment["ownership"].

Two different things, on purpose:
- `Commitment.ownership` = the project/owner decided for THAT email (what the ⓘ shows).
- the cache slot = the latest verdict for a counterparty, a HINT for the next decision,
  reused only on the same project (counterparty_evaluator._slot_applies). One person owns
  several projects — Sep 2026 prod: a card on the ">160 channels" thread showed the
  "Conference Selection Workflow" slot written from another thread a day earlier.

Kept import-light (no evaluator, no routes, no detector) so the display layer, the
dismiss route and the persist sites can use it without circular imports.
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional


def ownership_cache_key(
    counterparty_email_or_domain: Optional[str], counterparty_name: Optional[str],
) -> Optional[str]:
    """Slot key for a counterparty: email/domain preferred, else name; lowercased."""
    return (counterparty_email_or_domain or counterparty_name or "").strip().lower() or None


def _slot_key_for(commitment: Any) -> Optional[str]:
    return ownership_cache_key(
        getattr(commitment, "counterpartyEmailOrDomain", None),
        getattr(commitment, "counterpartyName", None),
    )


def ownership_for_commitment(commitment: Any) -> Optional[Dict[str, Any]]:
    """The project/owner verdict stored on this card. None = not assessed (rows from
    before Commitment.ownership existed, manual adds, split/merge). Never falls back to
    the counterparty's cache slot — that is another email's verdict."""
    tag = getattr(commitment, "ownership", None)
    return tag if isinstance(tag, dict) else None


def ownership_tag_for_atomic(atomic: Any) -> Optional[Dict[str, Any]]:
    """Build the Commitment.ownership payload from a detected atomic: the v2.9 tag fields,
    already overwritten by counterparty_evaluator.assess_atomic_ownership with whatever
    verdict actually decided it (reused same-project slot, standalone Gate C, user
    override). None when nothing was answered."""
    user_is_owner = getattr(atomic, "user_is_owner", None)
    project_label = getattr(atomic, "project_label", None)
    if user_is_owner is None and not project_label:
        return None
    return {
        "project_label": project_label,
        "project_owner": getattr(atomic, "project_owner", None),
        "user_is_owner": user_is_owner if isinstance(user_is_owner, bool) else None,
        "confidence": getattr(atomic, "ownership_confidence", None),
        "reasoning": getattr(atomic, "ownership_reasoning", None),
        "source": getattr(atomic, "ownership_source", None) or "detection",
    }


def record_user_ownership_correction(
    context: Any,
    commitment: Any,
    *,
    project_label: Optional[str],
    project_owner: Optional[str],
    user_is_owner: Optional[bool],
    reason: str,
) -> Optional[Dict[str, Any]]:
    """User corrected project/owner (wrong-WOO dismiss): write the correction on the card
    and overwrite this counterparty's slot with a sticky `override: "user"` entry scoped to
    the card's thread (`thread_id`). The evaluator reuses it on that thread or on a matching
    project label only — never on the person's other projects — honours it regardless of
    TTL, never evicts it and never overwrites it with a model verdict. Returns the written
    slot, or None when the commitment has no counterparty key."""
    key = _slot_key_for(commitment)
    if key is None:
        return None
    entry = {
        "project_label": project_label,
        "project_owner": project_owner,
        "user_is_owner": user_is_owner,
        "confidence": 1.0,
        "reasoning": reason,
        "evaluatedAt": datetime.now(timezone.utc).isoformat(),
        "override": "user",
        "source": "user",
        "thread_id": getattr(commitment, "sourceThreadId", None),
    }
    commitment.ownership = dict(entry)
    prior = (
        dict(context.responsibilityAssessment)
        if isinstance(context.responsibilityAssessment, dict) else {}
    )
    ownership = dict(prior.get("ownership") or {})
    ownership[key] = entry
    # New dict assignment (not in-place mutation) so SQLAlchemy sees the JSONB change.
    context.responsibilityAssessment = {**prior, "ownership": ownership}
    return ownership[key]
