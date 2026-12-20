"""'No longer needed' (moot) completion detection — parse + routing unit tests.

Mock-based (no DB / no LLM), mirroring test_followup_execution. Covers:
  - parse_completion_response reads cancellation_confidence
  - _route_one auto-closes on high cancellation (inbound + flag on) with
    closure_reason=no_longer_needed; and does NOT when flag off / outbound / low.
"""
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.config import settings
from app.models import ClosureChannel
from app.services.detection import completion_caller as cc
from app.services.detection.completion_detector import (
    CompletionDetectionResult,
    parse_completion_response,
)

# --- parse ---

def test_parse_reads_cancellation_confidence():
    r = parse_completion_response(
        '{"match_confidence":0.05,"coverage":"none","cancellation_confidence":0.9,"reasoning":"withdrawn"}'
    )
    assert r.cancellation_confidence == 0.9 and r.match_confidence == 0.05


def test_parse_defaults_cancellation_to_zero():
    r = parse_completion_response('{"match_confidence":0.8,"coverage":"full","reasoning":"done"}')
    assert r.cancellation_confidence == 0.0


# --- routing ---

def _cand(*, match=0.0, coverage="none", cancel=0.0, src_thread="t1"):
    commitment = MagicMock()
    commitment.id = "c1"
    commitment.userId = "u1"
    # Real string, not a MagicMock — the out-of-thread check compares it to the
    # routed email's thread_id ("t1" in _route → same-thread by default).
    commitment.sourceThreadId = src_thread
    result = CompletionDetectionResult(
        match_confidence=match, coverage=coverage, reasoning="r",
        cancellation_confidence=cancel,
    )
    return cc._Candidate(commitment=commitment, result=result)


@pytest.fixture
def routing(monkeypatch):
    """Patch the caller's thresholds + apply_completion; return the mock."""
    monkeypatch.setattr(cc, "threshold_for",
                        lambda commitment, *, level: 0.85 if level == "high" else 0.65)
    applied = MagicMock(return_value=(None, datetime(2026, 7, 18, tzinfo=timezone.utc)))
    monkeypatch.setattr(cc, "apply_completion", applied)
    return applied


def _route(cand, channel=ClosureChannel.inbound_implicit):
    return cc._route_one(MagicMock(), cand, channel=channel, artifact_id="m1", thread_id="t1")


def test_cancellation_auto_closes_when_enabled(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", True)
    decision, _ = _route(_cand(match=0.1, coverage="none", cancel=0.9))
    assert decision == "auto_closed"
    assert routing.call_args.kwargs.get("closure_reason") == "no_longer_needed"


def test_cancellation_ignored_when_flag_off(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", False)
    decision, _ = _route(_cand(match=0.1, coverage="none", cancel=0.9))
    assert decision != "auto_closed"
    assert routing.call_count == 0


def test_cancellation_ignored_on_outbound(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", True)
    decision, _ = _route(_cand(match=0.1, coverage="none", cancel=0.9),
                         channel=ClosureChannel.outbound_match)
    assert decision != "auto_closed"
    assert routing.call_count == 0


def test_low_cancellation_does_not_close(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", True)
    decision, _ = _route(_cand(match=0.1, coverage="none", cancel=0.5))
    assert decision != "auto_closed"
    assert routing.call_count == 0


def test_fulfillment_wins_over_cancellation(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", True)
    # High on BOTH — fulfillment (checked first) closes it as fulfilled, not moot.
    decision, _ = _route(_cand(match=0.95, coverage="full", cancel=0.95))
    assert decision == "auto_closed"
    assert routing.call_args.kwargs.get("closure_reason") is None


# --- out-of-thread strictness (wrong_email fix, Sep 2026) ---

def test_out_of_thread_medium_is_log_only(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_OUT_OF_THREAD_STRICT", True)
    # Medium band (0.65 <= 0.7 < 0.85), but the commitment came from another thread.
    decision, _ = _route(_cand(match=0.7, coverage="full", src_thread="OTHER"))
    assert decision == "below_threshold"


def test_out_of_thread_high_still_prompts_on_partial(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_OUT_OF_THREAD_STRICT", True)
    # High confidence but partial coverage → confirm prompt (never auto-close).
    decision, _ = _route(_cand(match=0.9, coverage="partial", src_thread="OTHER"))
    assert decision == "confirm_prompted"


def test_same_thread_medium_still_prompts(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_OUT_OF_THREAD_STRICT", True)
    decision, _ = _route(_cand(match=0.7, coverage="full", src_thread="t1"))
    assert decision == "confirm_prompted"


def test_out_of_thread_medium_prompts_when_flag_off(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_OUT_OF_THREAD_STRICT", False)
    decision, _ = _route(_cand(match=0.7, coverage="full", src_thread="OTHER"))
    assert decision == "confirm_prompted"


def test_missing_source_thread_fails_open(routing, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_COMPLETION_OUT_OF_THREAD_STRICT", True)
    decision, _ = _route(_cand(match=0.7, coverage="full", src_thread=None))
    assert decision == "confirm_prompted"
