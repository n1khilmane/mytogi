"""Pure tests (no DB, no Gemini) for the v2.9 detection ownership tag: how the tag the main
detector emits is written to the Gate C cache and consumed by assess_atomic_ownership."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.detection import counterparty_evaluator as ev

MOD = "app.services.detection.counterparty_evaluator"


def _ctx(ra=None):
    return SimpleNamespace(id=uuid4(), responsibilityAssessment=ra)


def _atomic(**kw):
    base = dict(
        description="Give Rafael the go-ahead on the migration calculator",
        counterparty_email_or_domain="rafael@acme.com", counterparty_name="Rafael Costa",
        project_label="Migration calculator", project_owner="Rafael Costa",
        user_is_owner=False, ownership_confidence=0.85,
        ownership_reasoning=None, ownership_source=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _slot(**kw):
    base = dict(
        project_label="Old", project_owner="Bob", user_is_owner=True, confidence=0.9,
        reasoning="r", evaluatedAt=datetime.now(timezone.utc).isoformat(),
    )
    base.update(kw)
    return base


class TestRecordDetectionOwnershipTag:
    def test_no_tag_or_no_context_or_no_key_returns_none(self):
        db = MagicMock()
        assert ev.record_detection_ownership_tag(
            db, user_id=1, context=_ctx({}), atomic=_atomic(user_is_owner=None),
            triggering_message_id="m", source="t") is None
        assert ev.record_detection_ownership_tag(
            db, user_id=1, context=None, atomic=_atomic(), triggering_message_id="m", source="t") is None
        assert ev.record_detection_ownership_tag(
            db, user_id=1, context=_ctx({}),
            atomic=_atomic(counterparty_email_or_domain="", counterparty_name=""),
            triggering_message_id="m", source="t") is None
        db.add.assert_not_called()

    def test_tag_written_with_source_detection_and_eval_row(self):
        db = MagicMock()
        ctx = _ctx({"decision": "user", "ownership": {"bob@x.com": _slot()}})
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(), triggering_message_id="m1", source="inbound_holding_bucket")
        assert res is not None and res.user_is_owner is False and res.confidence == 0.85
        slot = ctx.responsibilityAssessment["ownership"]["rafael@acme.com"]
        assert slot["source"] == "detection"
        assert slot["project_owner"] == "Rafael Costa" and slot["user_is_owner"] is False
        assert ctx.responsibilityAssessment["decision"] == "user"          # Gate A untouched
        assert "bob@x.com" in ctx.responsibilityAssessment["ownership"]    # sibling slot kept
        db.add.assert_called_once()
        row = db.add.call_args.args[0]
        assert row.evaluationDecision == "responsibility_gate"
        assert row.payload["source"] == "detection" and row.payload["gate_source"] == "inbound_holding_bucket"

    def test_user_override_wins_returns_none_and_writes_nothing(self):
        """An override applies to the thread it was made on (or a matching project label)."""
        db = MagicMock()
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot(override="user", user_is_owner=True, thread_id="t1")}})
        before = dict(ctx.responsibilityAssessment["ownership"]["rafael@acme.com"])
        assert ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(), triggering_message_id="m", source="t",
            triggering_thread_id="t1") is None
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"] == before
        db.add.assert_not_called()

    def test_fresh_more_confident_slot_beats_weaker_new_tag(self):
        """The Jordan/Rafael case: inbound seeded user_is_owner=False @0.85; the outbound
        'go ahead' reply's own tag says True @0.4 → the inbound verdict must win."""
        db = MagicMock()
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot(
            user_is_owner=False, confidence=0.85, project_label="Migration calculator",
            project_owner="Rafael Costa", source="detection")}})  # same project as the reply's tag
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(user_is_owner=True, ownership_confidence=0.4),
            triggering_message_id="m", source="outbound_delegation")
        assert res.user_is_owner is False and res.confidence == 0.85
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"]["user_is_owner"] is False
        db.add.assert_not_called()

    def test_tag_below_trust_floor_is_ignored_and_not_cached(self):
        """A fail-open 'true @ 0.4' from a quote-stripped reply must not decide or shadow."""
        db = MagicMock()
        ctx = _ctx({})
        assert ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(user_is_owner=True, ownership_confidence=0.4),
            triggering_message_id="m", source="outbound_delegation") is None
        assert not (ctx.responsibilityAssessment or {}).get("ownership")
        db.add.assert_not_called()

    def test_stale_slot_is_replaced_by_new_tag(self):
        db = MagicMock()
        old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot(user_is_owner=True, confidence=0.99, evaluatedAt=old)}})
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(), triggering_message_id="m", source="t")
        assert res.user_is_owner is False
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"]["source"] == "detection"


class TestAssessAtomicOwnershipWithTag:
    def _kwargs(self, ctx, atomic, source="outbound_delegation"):
        return dict(
            user_id=1, context=ctx, atomic=atomic, triggering_message_id="m",
            triggering_message_body="b", triggering_message_from="rafael@acme.com",
            triggering_message_to="alex@acme.com", triggering_message_subject="s",
            user_name="Alex", user_email="alex@acme.com", org_domains=["acme.com"],
            capture=None, triggering_message_cc="", source=source,
        )

    @pytest.mark.asyncio
    async def test_confident_not_owner_tag_decides_without_llm(self):
        db = MagicMock()
        atomic = _atomic()
        with patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch(f"{MOD}.assess_context_responsibility", new=AsyncMock()) as llm:
            verdict = await ev.assess_atomic_ownership(db, **self._kwargs(_ctx({}), atomic))
        assert verdict.user_is_owner is False and verdict.confidence == 0.85 and verdict.source == "detection"
        llm.assert_not_called()
        assert atomic.ownership_source == "detection"
        # Slot seeded; the ownership_gate row is written after persist by _apply_ownership_gate.
        assert [c.args[0].evaluationDecision for c in db.add.call_args_list] == ["responsibility_gate"]

    @pytest.mark.asyncio
    async def test_no_tag_falls_through_to_standalone_gate_c(self):
        fallback = ev.ResponsibilityResult("user", 0.9, "llm", suppressed=False, user_is_owner=True, source="llm")
        atomic = _atomic(user_is_owner=None)
        with patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch(f"{MOD}.assess_context_responsibility", new=AsyncMock(return_value=fallback)) as llm:
            verdict = await ev.assess_atomic_ownership(
                MagicMock(), **self._kwargs(_ctx({}), atomic, source="inbound_new_record"))
        assert verdict is fallback
        llm.assert_called_once()
        assert atomic.user_is_owner is True and atomic.ownership_source == "llm"

    @pytest.mark.asyncio
    async def test_weak_tag_falls_through_to_standalone_gate_c(self):
        fallback = ev.ResponsibilityResult("user", 0.9, "llm", suppressed=False, user_is_owner=True, source="llm")
        with patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch(f"{MOD}.assess_context_responsibility", new=AsyncMock(return_value=fallback)) as llm:
            verdict = await ev.assess_atomic_ownership(
                MagicMock(), **self._kwargs(_ctx({}), _atomic(user_is_owner=False, ownership_confidence=0.5)))
        assert verdict is fallback
        llm.assert_called_once()

    @pytest.mark.asyncio
    async def test_flag_off_ignores_tag(self):
        fallback = ev.ResponsibilityResult("user", 0.9, "llm", suppressed=False, user_is_owner=True, source="llm")
        with patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", False), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch(f"{MOD}.assess_context_responsibility", new=AsyncMock(return_value=fallback)) as llm:
            assert await ev.assess_atomic_ownership(MagicMock(), **self._kwargs(_ctx({}), _atomic())) is fallback
        llm.assert_called_once()
