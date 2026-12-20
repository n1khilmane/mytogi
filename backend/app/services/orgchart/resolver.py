"""Name/email lookup against a parsed org chart.

Currently exact-match only (case-insensitive). Nickname expansion is a
follow-up — see plan open question #3.
"""
from __future__ import annotations

from typing import Any, Dict, List


def lookup_by_name(members: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    """Return all members whose name matches the query (case-insensitive,
    full or first-token). Multi-result return signals an ambiguity the
    caller must resolve."""
    if not query:
        return []
    q = query.strip().lower()
    if not q:
        return []
    exact = [m for m in members if (m.get("name") or "").strip().lower() == q]
    if exact:
        return exact
    # First-token (handles "Steffen" → Steffen Osterfeld + Steffen Brandt)
    return [
        m for m in members
        if (m.get("name") or "").strip().lower().split()[:1] == [q]
    ]


def lookup_by_email(members: List[Dict[str, Any]], email: str) -> Dict[str, Any] | None:
    if not email:
        return None
    e = email.strip().lower()
    for m in members:
        if (m.get("email") or "").strip().lower() == e:
            return m
    return None
