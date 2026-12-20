"""Corpus-driven acceptance test for kill_filter spam detection.

Reads `tests/fixtures/spam_corpus.json` (gitignored; built by
`scripts/build_spam_corpus.py`). Each entry has a known label
(`spam` or `legit`) and the raw email content. We run apply_kill_filter
with a clean DB mock (so Rules 1z and the spam-feedback override are
inert — we are testing the deterministic rules in isolation) and check
kill rate against the doc §5.1 targets:

    * ≥ 95% kill rate on `spam`-labeled emails
    * ≤  5% kill rate on `legit`-labeled emails

Skipped when the fixture file is absent.
"""
from __future__ import annotations

import json
import uuid as _uuid_mod
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

from app.services.detection.kill_filter import apply_kill_filter

FIXTURE = Path(__file__).parent / "fixtures" / "spam_corpus.json"
SPAM_KILL_TARGET = 0.95
LEGIT_KILL_CEILING = 0.05


def _load_corpus() -> List[Dict[str, Any]]:
    if not FIXTURE.exists():
        pytest.skip(
            f"spam corpus fixture not found at {FIXTURE}. "
            "Build it with `python -m scripts.build_spam_corpus --out tests/fixtures/spam_corpus.json`"
        )
    with FIXTURE.open(encoding="utf-8") as f:
        return json.load(f)


def _clean_db():
    """DB mock where every chain returns None — feedback rules sit out,
    rules 1h/1i/1j/1k are tested in isolation."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.join.return_value = chain
    chain.order_by.return_value = chain
    chain.first.return_value = None
    db.query.return_value = chain
    return db


@pytest.fixture(autouse=True)
def _enable_v22_flag(monkeypatch):
    from app.config import settings as app_settings
    monkeypatch.setattr(app_settings, "ENABLE_DETECTION_V22_FIXES", True, raising=False)
    from app.services.integrations import hubspot_contacts
    hubspot_contacts.clear_cache()
    yield


def _kill_one(entry: Dict[str, Any]):
    db = _clean_db()
    user_domain = entry.get("user_domain") or "lumen-instruments.example"
    with patch(
        "app.services.integrations.hubspot_contacts.hubspot_domain_has_contact",
        return_value=False,
    ):
        return apply_kill_filter(
            subject=entry.get("subject") or "",
            from_address=entry.get("from") or "",
            headers=entry.get("headers") or {},
            recipients=[entry.get("to") or f"recipient@{user_domain}"],
            body=entry.get("body") or "",
            user_ignore_list=[],
            user_domain=user_domain,
            db=db,
            user_id=_uuid_mod.uuid4(),
            hubspot_api_key=None,
            gmail_message_id=entry.get("gmail_message_id"),
            thread_id=entry.get("thread_id"),
        )


def test_corpus_kill_rates():
    corpus = _load_corpus()
    if not corpus:
        pytest.skip("corpus is empty")

    spam_total = 0
    spam_killed = 0
    legit_total = 0
    legit_killed = 0

    misclassified_spam: List[Dict[str, Any]] = []
    misclassified_legit: List[Dict[str, Any]] = []

    for entry in corpus:
        label = entry.get("label", "spam")
        result = _kill_one(entry)
        if label == "spam":
            spam_total += 1
            if result.killed:
                spam_killed += 1
            else:
                misclassified_spam.append({
                    "from": entry.get("from"),
                    "subject": entry.get("subject"),
                    "feedback_text": entry.get("feedback_text"),
                })
        else:  # legit
            legit_total += 1
            if result.killed:
                legit_killed += 1
                misclassified_legit.append({
                    "from": entry.get("from"),
                    "subject": entry.get("subject"),
                    "rule": result.rule,
                })

    spam_kill_rate = (spam_killed / spam_total) if spam_total else 1.0
    legit_kill_rate = (legit_killed / legit_total) if legit_total else 0.0

    print(
        f"\nCorpus results — spam: {spam_killed}/{spam_total} "
        f"({spam_kill_rate:.1%} killed); legit: {legit_killed}/{legit_total} "
        f"({legit_kill_rate:.1%} false-killed)"
    )
    if misclassified_spam:
        print(f"Spam that slipped through ({len(misclassified_spam)}):")
        for e in misclassified_spam[:20]:
            print(f"  - {e['from']!r} {e['subject']!r}")
    if misclassified_legit:
        print(f"Legit incorrectly killed ({len(misclassified_legit)}):")
        for e in misclassified_legit[:20]:
            print(f"  - rule={e['rule']} {e['from']!r} {e['subject']!r}")

    if spam_total:
        assert spam_kill_rate >= SPAM_KILL_TARGET, (
            f"Spam kill rate {spam_kill_rate:.1%} below target {SPAM_KILL_TARGET:.0%}; "
            f"missed {len(misclassified_spam)} out of {spam_total}"
        )
    if legit_total:
        assert legit_kill_rate <= LEGIT_KILL_CEILING, (
            f"Legit false-kill rate {legit_kill_rate:.1%} above ceiling {LEGIT_KILL_CEILING:.0%}; "
            f"falsely killed {len(misclassified_legit)} out of {legit_total}"
        )
