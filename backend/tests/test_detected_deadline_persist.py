"""Single-atomic persistence must carry the LLM-detected explicit deadline into
Commitment.deadlines, so it flows to_display_response().suggestedDueDate -> Task.dueDate
(the calendar icon). Composed rows already did this; the passthrough path regressed it.
Mocked DB (no Postgres), matching the suite's pure-function style.
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock

from app.models import OutputClass, SignalSourceType
from app.services.detection import post_processor as pp
from app.services.detection.commitment_detector import DetectedCommitment


def make_atomic(deadline_iso, *, output_class="user_commitment"):
    return DetectedCommitment(
        type="standard",
        direction="made",
        explicit_or_implicit="explicit",
        description="Send the Q3 quote",
        source_text="Send the Q3 quote by Friday",
        title="Send Q3 quote",
        estimated_minutes=15,
        flags=[],
        confidence={"action": "high", "actor": "high", "temporal": "high", "composite": "high"},
        output_class=output_class,
        counterparty_name="Priya Nair",
        counterparty_email_or_domain="priya@vector-labs.example",
        context_label="Vector Labs",
        action_deadline_iso=deadline_iso,
    )


def _persist(db, atomic, output_class=OutputClass.user_commitment):
    return pp._persist_single_atomic(
        db, uuid.uuid4(), atomic,
        output_class=output_class,
        src_type=SignalSourceType.email,
        source_id="m1",
        context=None,
        source_ref="subj",
        source_thread_id="t1",
        source_sender="a@x.com",
        deal_id=None,
        org_domains=[],
        source_type_raw="email",
    )


def test_explicit_deadline_persisted_to_deadlines(monkeypatch):
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    out = _persist(MagicMock(), make_atomic("2026-07-10"))
    assert out is not None
    assert out.deadlines == {"explicit_deadline": "2026-07-10"}


def test_no_deadline_leaves_deadlines_none(monkeypatch):
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    out = _persist(MagicMock(), make_atomic(None))
    assert out is not None
    assert out.deadlines is None


def test_deadline_also_persisted_for_counterparty(monkeypatch):
    # Same field on the counterparty path (WOO due dates + follow-up scheduling benefit).
    monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
    monkeypatch.setattr(pp, "_find_open_counterparty_row", lambda *a, **k: None)
    out = _persist(
        MagicMock(),
        make_atomic("2026-08-01", output_class="counterparty_commitment"),
        output_class=OutputClass.counterparty_commitment,
    )
    assert out is not None
    assert out.deadlines == {"explicit_deadline": "2026-08-01"}
