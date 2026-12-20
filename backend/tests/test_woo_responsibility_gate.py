"""WOO Responsibility Gate — pure-function unit tests (no DB, no LLM).

Covers the two gates' parsing/decision logic:
  Gate B (dependency): user_dependency parsing on DetectedCommitment.
  Gate A (responsibility): response parsing + cache→suppress decision + profile format.

Behavioral end-to-end coverage (LLM) lives in tests/run_woo_responsibility_eval.py.
"""
from app.config import settings
from app.services.detection.commitment_detector import _validate_commitment
from app.services.detection.counterparty_evaluator import (
    _format_responsibility_profile,
    _parse_responsibility_response,
    _responsibility_from_cache,
    _should_skip_by_ownership,
)


def _raw(**over):
    base = {
        "type": "received",
        "output_class": "counterparty_commitment",
        "direction": "received",
        "description": "Send the signed MSA",
        "source_text": "I'll send you the signed MSA Friday",
        "confidence": {"action": "high", "actor": "high", "temporal": "high"},
    }
    base.update(over)
    return base


# --- Gate B: user_dependency parsing (strict bool; missing/non-bool → None = fail-open) ---

def test_user_dependency_true():
    c = _validate_commitment(_raw(user_dependency=True))
    assert c is not None and c.user_dependency is True


def test_user_dependency_false():
    c = _validate_commitment(_raw(user_dependency=False))
    assert c is not None and c.user_dependency is False


def test_user_dependency_missing_is_none():
    c = _validate_commitment(_raw())
    assert c is not None and c.user_dependency is None


def test_user_dependency_nonbool_is_none():
    # A truthy string must NOT be read as a real False/True — treat as unanswered.
    c = _validate_commitment(_raw(user_dependency="false"))
    assert c is not None and c.user_dependency is None


# --- Gate A: response parsing ---

def test_responsibility_parse_valid():
    parsed = _parse_responsibility_response('{"decision":"other","confidence":0.9,"reasoning":"x"}')
    assert parsed is not None
    assert parsed["decision"] == "other" and parsed["confidence"] == 0.9 and parsed["reasoning"] == "x"
    # v2 fields absent → None (fail-open)
    assert parsed["user_is_owner"] is None and parsed["project_owner"] is None


def test_responsibility_parse_clamps_and_fenced():
    parsed = _parse_responsibility_response('```json\n{"decision":"user","confidence":1.7}\n```')
    assert parsed is not None and parsed["decision"] == "user" and parsed["confidence"] == 1.0


def test_responsibility_parse_v2_fields():
    parsed = _parse_responsibility_response(
        '{"decision":"other","confidence":0.9,"reasoning":"x",'
        '"project_label":"QBO admin","project_owner":"rafael@acme.com","user_is_owner":false}'
    )
    assert parsed is not None
    assert parsed["user_is_owner"] is False
    assert parsed["project_owner"] == "rafael@acme.com"
    assert parsed["project_label"] == "QBO admin"


def test_responsibility_parse_v2_nonbool_owner_is_none():
    parsed = _parse_responsibility_response(
        '{"decision":"user","confidence":0.9,"user_is_owner":"false"}'
    )
    assert parsed is not None and parsed["user_is_owner"] is None


def test_responsibility_parse_bad_decision_is_none():
    assert _parse_responsibility_response('{"decision":"maybe","confidence":0.9}') is None
    assert _parse_responsibility_response("not json") is None


# --- Gate A: cache → suppress decision ---

def test_cache_suppresses_other_high_confidence():
    r = _responsibility_from_cache({"decision": "other", "confidence": 0.9, "reasoning": "not user's deal"})
    assert r.suppressed is True and r.decision == "other"


def test_cache_below_threshold_not_suppressed():
    below = settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD - 0.1
    r = _responsibility_from_cache({"decision": "other", "confidence": below})
    assert r.suppressed is False


def test_cache_user_and_shared_not_suppressed():
    assert _responsibility_from_cache({"decision": "user", "confidence": 0.99}).suppressed is False
    assert _responsibility_from_cache({"decision": "shared", "confidence": 0.99}).suppressed is False


def test_cache_override_never_suppressed():
    r = _responsibility_from_cache({"decision": "other", "confidence": 0.99, "override": "user"})
    assert r.suppressed is False


# --- Gate C: ownership hard-skip decision ---

def test_ownership_skip_when_confident_not_owner():
    if not settings.ENABLE_WOO_OWNERSHIP_GATE:
        return
    r = _responsibility_from_cache(
        {"decision": "user", "confidence": 0.9, "user_is_owner": False}
    )
    assert _should_skip_by_ownership(r) is True


def test_ownership_no_skip_below_threshold():
    below = settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD - 0.1
    r = _responsibility_from_cache(
        {"decision": "user", "confidence": below, "user_is_owner": False}
    )
    assert _should_skip_by_ownership(r) is False


def test_ownership_fail_open_when_unanswered():
    r = _responsibility_from_cache({"decision": "user", "confidence": 0.99})
    assert r.user_is_owner is None
    assert _should_skip_by_ownership(r) is False
    assert _should_skip_by_ownership(None) is False


def test_ownership_override_unskips():
    r = _responsibility_from_cache(
        {"decision": "other", "confidence": 0.99, "user_is_owner": False, "override": "user"}
    )
    assert r.user_is_owner is True
    assert _should_skip_by_ownership(r) is False


# --- Gate A: profile formatting ---

def test_empty_profile_render():
    assert _format_responsibility_profile(None) == "(none provided)"


# --- Gate C ↔ Gate A cache-slot isolation (the PR-review severe finding) ---

def test_gate_c_verdict_never_poisons_gate_a_slot(monkeypatch):
    """A Gate C per-commitment 'other/not owner' verdict must not become the Gate A
    whole-context assessment (which would suppress ALL WOO creation for 7 days)."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from app.services.detection import counterparty_evaluator as ce

    if not settings.ENABLE_WOO_RESPONSIBILITY_GATE:
        return

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    context = SimpleNamespace(
        id="ctx-1", name="QBO", type=None, stage=None, responsibilityAssessment=None,
    )
    common = dict(
        user_id="u1", context=context, triggering_message_id="m1",
        triggering_message_body="body", triggering_message_from="a@x.com",
        triggering_message_to="b@y.com", triggering_message_subject="s",
        user_name="U", user_email="b@y.com", org_domains=["y.com"], capture=None,
    )

    calls = []

    def fake_generate(prompt):
        calls.append(prompt)
        return SimpleNamespace(
            text='{"decision":"other","confidence":0.9,"reasoning":"colleague project",'
                 '"project_label":"QBO","project_owner":"rafael","user_is_owner":false}',
            model_name="fake", latency_ms=1, prompt_tokens=1, response_tokens=1,
        )

    monkeypatch.setattr(ce, "_generate", fake_generate)

    # Gate C call — per-commitment verdict.
    r = asyncio.run(ce.assess_context_responsibility(
        db, commitment_description="remove QBO users",
        commitment_counterparty="rafael@x.com", **common,
    ))
    assert r.user_is_owner is False and r.suppressed is False
    cached = context.responsibilityAssessment
    assert "rafael@x.com" in cached["ownership"]
    # Gate A slot untouched — no whole-context decision was written.
    assert "decision" not in cached

    # Gate A call — must NOT hit the Gate C verdict as a fresh cache; runs its own LLM.
    n_before = len(calls)
    r2 = asyncio.run(ce.assess_context_responsibility(db, **common))
    assert len(calls) == n_before + 1  # fresh Gate A evaluation, not a poisoned cache hit
    # And its write preserves the Gate C ownership sub-dict.
    assert "rafael@x.com" in context.responsibilityAssessment["ownership"]
    assert context.responsibilityAssessment["decision"] == "other"
    assert r2.suppressed is True  # genuinely judged by its OWN call — allowed

    # Gate C cache hit on repeat — no extra LLM call.
    n_before = len(calls)
    r3 = asyncio.run(ce.assess_context_responsibility(
        db, commitment_description="remove QBO users",
        commitment_counterparty="rafael@x.com", **common,
    ))
    assert len(calls) == n_before and r3.user_is_owner is False
