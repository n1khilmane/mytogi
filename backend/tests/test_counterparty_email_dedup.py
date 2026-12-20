"""Unit tests for counterparty email-level dedup (ENABLE_COUNTERPARTY_EMAIL_DEDUP).

Guards the rule: at most ONE open counterparty_commitment per (email message,
counterparty). Enforced in post_processor._persist_single_atomic so it covers all
three counterparty persist paths (holding bucket, coverage-gate new-record, outbound
delegation). These tests mock the DB-touching helpers so they run without Postgres —
matching the pure-function style of the rest of the suite.
"""
from __future__ import annotations

import types
import uuid
from unittest.mock import MagicMock

from app.config import settings
from app.models import OutputClass, SignalSourceType
from app.services.detection import post_processor as pp
from app.services.detection.commitment_detector import DetectedCommitment


def make_cp_atomic(
    description: str,
    *,
    name: str | None = "John Huckans",
    email: str | None = "john@northfield-university.example",
) -> DetectedCommitment:
    return DetectedCommitment(
        type="received",
        direction="received",
        explicit_or_implicit="explicit",
        description=description,
        source_text=description,
        title=description[:80],
        estimated_minutes=15,
        flags=[],
        confidence={"action": "high", "actor": "high", "temporal": "high", "composite": "high"},
        output_class="counterparty_commitment",
        counterparty_name=name,
        counterparty_email_or_domain=email,
        context_label=None,
        action_deadline_iso=None,
    )


def _persist(db, atomic, **over):
    kw = dict(
        output_class=OutputClass.counterparty_commitment,
        src_type=SignalSourceType.email,
        source_id="msg1",
        context=None,
        source_ref="RE: Signal Sequencer 8/2",
        source_thread_id="thr1",
        source_sender="john@northfield-university.example",
        deal_id=None,
        org_domains=[],
        source_type_raw="email",
    )
    kw.update(over)
    return pp._persist_single_atomic(db, uuid.uuid4(), atomic, **kw)


# --- the guard: fold + skip when an open counterparty row already exists ----------

def test_dedup_folds_and_skips_when_existing(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COUNTERPARTY_EMAIL_DEDUP", True)
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    existing = types.SimpleNamespace(id=uuid.uuid4(), compositionMetadata=None)
    monkeypatch.setattr(pp, "_find_open_counterparty_row", lambda *a, **k: existing)

    db = MagicMock()
    out = _persist(db, make_cp_atomic("Confirm if daisy-chaining reaches 4 analog outputs"))

    assert out is None  # no new row
    folded = existing.compositionMetadata["folded_atomics"]
    assert len(folded) == 1
    assert folded[0]["description"].startswith("Confirm if daisy-chaining")
    db.add.assert_not_called()  # no new Commitment / event row created


def test_no_existing_creates_row(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COUNTERPARTY_EMAIL_DEDUP", True)
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_find_open_counterparty_row", lambda *a, **k: None)

    db = MagicMock()
    out = _persist(db, make_cp_atomic("Reply with desired number of analog outputs"))

    assert out is not None
    assert out.outputClass == OutputClass.counterparty_commitment
    assert db.add.called  # the new row (+ detected event) were added


def test_flag_off_bypasses_guard(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COUNTERPARTY_EMAIL_DEDUP", False)
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    seen = {"n": 0}

    def _find(*a, **k):
        seen["n"] += 1
        return object()

    monkeypatch.setattr(pp, "_find_open_counterparty_row", _find)

    db = MagicMock()
    out = _persist(db, make_cp_atomic("Anything"))

    assert out is not None      # created — guard skipped entirely
    assert seen["n"] == 0       # existence check never consulted


def test_user_commitment_not_deduped(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COUNTERPARTY_EMAIL_DEDUP", True)
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    seen = {"n": 0}

    def _find(*a, **k):
        seen["n"] += 1
        return object()

    monkeypatch.setattr(pp, "_find_open_counterparty_row", _find)

    db = MagicMock()
    out = _persist(db, make_cp_atomic("X"), output_class=OutputClass.user_commitment)

    assert out is not None
    assert seen["n"] == 0       # guard only applies to counterparty_commitment


# --- helper unit tests ------------------------------------------------------------

def test_fold_accumulates_and_preserves_existing_meta():
    existing = types.SimpleNamespace(compositionMetadata={"other": 1})
    pp._fold_atomic_into(existing, make_cp_atomic("a"))
    pp._fold_atomic_into(existing, make_cp_atomic("b"))

    fa = existing.compositionMetadata["folded_atomics"]
    assert [x["description"] for x in fa] == ["a", "b"]
    assert existing.compositionMetadata["other"] == 1  # untouched


def test_find_returns_none_without_query_when_no_counterparty_key():
    db = MagicMock()
    atomic = make_cp_atomic("x", name=None, email=None)
    out = pp._find_open_counterparty_row(db, uuid.uuid4(), SignalSourceType.email, "m", atomic)
    assert out is None
    db.query.assert_not_called()
