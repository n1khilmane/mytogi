"""Thread-level user_commitment dedup (v2.7) — wiring tests, mock-based (no DB).

Guards: successive replies on one thread re-emitting the same ask must not create
a second identical card, including after the user dismissed the first one (Sep 2026
prod: 'Respond to Maya on Natalia's return' suggested and dismissed twice).
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import pytest

from app.models import OutputClass, SignalSourceType
from app.services.detection import post_processor as pp
from app.services.detection.commitment_detector import DetectedCommitment


def _user_atomic(description: str) -> DetectedCommitment:
    return DetectedCommitment(
        type="response",
        direction="made",
        explicit_or_implicit="explicit",
        description=description,
        source_text=description,
        title=description[:80],
        confidence={"action": "high", "actor": "high", "temporal": "high", "composite": "high"},
        output_class="user_commitment",
    )


def _persist(db, atomic, **over):
    kw = dict(
        output_class=OutputClass.user_commitment,
        src_type=SignalSourceType.email,
        source_id="msg2",
        context=None,
        source_ref="Re: Natalia's proposed return",
        source_thread_id="thr1",
        source_sender="mpg@acme.com",
        deal_id=None,
        org_domains=[],
        source_type_raw="email",
    )
    kw.update(over)
    return pp._persist_single_atomic(db, uuid.uuid4(), atomic, **kw)


@pytest.fixture(autouse=True)
def _no_source_dup(monkeypatch):
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)


def test_thread_duplicate_skipped(monkeypatch):
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: True)
    created = _persist(MagicMock(), _user_atomic("Respond to Maya on Natalia's return."))
    assert created is None


def test_no_thread_id_fails_open(monkeypatch):
    called = []
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: called.append(1) or True)
    db = MagicMock()
    _persist(db, _user_atomic("Respond to Maya on Natalia's return."), source_thread_id=None)
    # Without a thread id the check must not even run (and the row proceeds to persist).
    assert called == []


def test_counterparty_rows_not_thread_deduped(monkeypatch):
    """The thread dedup is user_commitment-only — counterparty rows have their own
    email-level dedup and legitimately repeat across a thread's evolution."""
    called = []
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: called.append(1) or True)
    atomic = _user_atomic("Rafael to send the amended return.")
    atomic.output_class = "counterparty_commitment"
    _persist(MagicMock(), atomic, output_class=OutputClass.counterparty_commitment)
    assert called == []
