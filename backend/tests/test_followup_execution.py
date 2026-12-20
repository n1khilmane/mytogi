"""Follow-up Execution (Spec 5) — unit tests for the core cadence + tone + reject logic.

Pure-function + SQLAlchemy-mock tests (no DB), mirroring test_counterparty_closure_service.
"""
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.config import settings
from app.models import FollowupDraftStatus
from app.services.followup import followup_service as fs
from app.services.followup import kit_followup as kf


def _mk_db(deps=None):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = deps or []
    return db


def _mk_dep(**kw):
    d = MagicMock()
    d.id = uuid.uuid4()
    d.userId = uuid.uuid4()
    d.primaryContextId = uuid.uuid4()
    d.priorFollowUpCount = 0
    d.nextFollowUpAt = None
    d.lastFollowUpSentAt = None
    d.failedNudgeCount = 0
    d.sourceThreadId = "thread1"
    d.counterpartyEmailOrDomain = "cp@acme.com"
    for k, v in kw.items():
        setattr(d, k, v)
    return d


def _mk_draft(**kw):
    d = MagicMock()
    d.id = uuid.uuid4()
    d.userId = uuid.uuid4()
    d.contextId = uuid.uuid4()
    d.leadCommitmentId = uuid.uuid4()
    d.dependencyIds = []
    d.status = FollowupDraftStatus.ready
    for k, v in kw.items():
        setattr(d, k, v)
    return d


class TestResetWindow:
    def test_progression(self):
        # 1st send → 3bd, 2nd → 5bd, 3rd+ → 7bd (Cadence Independence).
        assert fs.reset_window_for(1) == settings.FOLLOWUP_RESET_BUSINESS_DAYS[0]
        assert fs.reset_window_for(2) == settings.FOLLOWUP_RESET_BUSINESS_DAYS[1]
        assert fs.reset_window_for(3) == settings.FOLLOWUP_RESET_BUSINESS_DAYS[2]
        assert fs.reset_window_for(4) == settings.FOLLOWUP_RESET_BUSINESS_DAYS[2]  # clamps to 7
        assert fs.reset_window_for(1) == 3
        assert fs.reset_window_for(3) == 7


class TestStrategicDetection:
    def test_executive_is_strategic(self):
        assert kf.is_strategic_relationship(role="executive", account_type=None,
                                            counterparty_kind="external", surface_only=False)

    def test_kol_account_is_strategic(self):
        assert kf.is_strategic_relationship(role=None, account_type="kol",
                                            counterparty_kind="external", surface_only=False)

    def test_regulatory_is_strategic(self):
        assert kf.is_strategic_relationship(role=None, account_type="regulatory_body",
                                            counterparty_kind="external", surface_only=False)

    def test_surface_only_pref_is_strategic(self):
        assert kf.is_strategic_relationship(role=None, account_type=None,
                                            counterparty_kind="external", surface_only=True)

    def test_plain_external_not_strategic(self):
        assert not kf.is_strategic_relationship(role="end_user", account_type=None,
                                                counterparty_kind="external", surface_only=False)


class TestToneBlock:
    def test_level_0_collegial(self):
        assert "Collegial" in kf._tone_block(0, strategic=False)

    def test_level_1_direct(self):
        assert "direct" in kf._tone_block(1, strategic=False).lower()

    def test_level_3_strategic_caps_low_pressure(self):
        block = kf._tone_block(2, strategic=True)
        assert "Strategic relationship" in block
        assert "escalate" in block.lower()  # "Do NOT escalate"

    def test_level_3_nonstrategic_offers_offramp(self):
        block = kf._tone_block(3, strategic=False)
        assert "off-ramp" in block.lower()


class TestRejectRouting:
    def test_invalid_reason_raises(self):
        db, draft = _mk_db(), _mk_draft()
        with pytest.raises(ValueError):
            fs.reject_draft(db, draft=draft, reason="bogus", actor="u@x.com")

    def test_not_ready_snoozes_and_rejects(self):
        dep = _mk_dep()
        db = _mk_db(deps=[dep])
        draft = _mk_draft(dependencyIds=[str(dep.id)])
        out = fs.reject_draft(db, draft=draft, reason="not_ready", actor="u@x.com", snooze_hours=48)
        assert out["reason"] == "not_ready"
        assert draft.status == FollowupDraftStatus.rejected
        assert dep.nextFollowUpAt is not None  # cooldown applied

    def test_other_records_selector_and_freetext(self):
        dep = _mk_dep()
        db = _mk_db(deps=[dep])
        draft = _mk_draft(dependencyIds=[str(dep.id)])
        fs.reject_draft(db, draft=draft, reason="other", actor="u@x.com",
                        timing_or_draft="timing", free_text="too soon")
        assert draft.rejectedReason == "other"
        assert draft.rejectTimingOrDraft == "timing"
        assert draft.rejectFreeText == "too soon"


class TestFollowupSnooze:
    """WOO follow-up snooze — mute the nudge until a date + hold the draft, and auto-wake."""

    def test_snooze_sets_nextfollowup_and_holds_draft(self, monkeypatch):
        dep = _mk_dep(nextFollowUpAt=None)
        draft = _mk_draft(status=FollowupDraftStatus.ready)
        db = MagicMock()
        monkeypatch.setattr(fs, "_group_deps", lambda db, *, commitment: [dep])
        monkeypatch.setattr(fs, "_active_drafts_for", lambda db, *, commitment: [draft])
        until = datetime.now(timezone.utc) + timedelta(days=14)
        out = fs.snooze_followup_until(db, commitment=_mk_dep(), until=until, actor="u@x.com")
        assert out == until
        assert dep.nextFollowUpAt == until          # nudge muted until the date
        assert draft.status == FollowupDraftStatus.rejected  # draft held → clears "Follow up required"
        assert draft.rejectedReason == "not_ready"
        assert db.add.called                        # snooze event logged

    def test_snooze_never_shortens_an_existing_cooldown(self, monkeypatch):
        far = datetime.now(timezone.utc) + timedelta(days=30)
        dep = _mk_dep(nextFollowUpAt=far)
        db = MagicMock()
        monkeypatch.setattr(fs, "_group_deps", lambda db, *, commitment: [dep])
        monkeypatch.setattr(fs, "_active_drafts_for", lambda db, *, commitment: [])
        until = datetime.now(timezone.utc) + timedelta(days=7)
        fs.snooze_followup_until(db, commitment=_mk_dep(), until=until, actor="u")
        assert dep.nextFollowUpAt == far            # max(until, existing) keeps the later gate

    def test_wake_resets_nextfollowup_to_now(self, monkeypatch):
        dep = _mk_dep(nextFollowUpAt=datetime.now(timezone.utc) + timedelta(days=10))
        db = MagicMock()
        monkeypatch.setattr(fs, "_group_deps", lambda db, *, commitment: [dep])
        fs.wake_followup(db, commitment=_mk_dep(), actor="system", reason="counterparty_reply")
        assert dep.nextFollowUpAt <= datetime.now(timezone.utc) + timedelta(seconds=5)


class TestAutoWakeMatch:
    """Auto-wake sender→counterparty matching (evaluator helper)."""

    def _rec(self, cp):
        r = MagicMock()
        r.counterpartyEmailOrDomain = cp
        return r

    def test_email_and_domain_match(self):
        from app.services.detection.counterparty_evaluator import _sender_is_counterparty
        assert _sender_is_counterparty("Dana <dana@acme.com>", self._rec("dana@acme.com")) is True
        assert _sender_is_counterparty("dana@acme.com", self._rec("acme.com")) is True

    def test_non_counterparty_and_internal_sentinel_ignored(self):
        from app.services.detection.counterparty_evaluator import _sender_is_counterparty
        assert _sender_is_counterparty("someone@other.com", self._rec("acme.com")) is False
        assert _sender_is_counterparty("x@acme.com", self._rec("__internal__")) is False


class TestAutoDraftPreference:
    def test_default_yes_when_no_rows(self):
        from app.models import FollowupAutoDraft
        from app.services.followup.trigger import get_auto_draft_preference
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        assert get_auto_draft_preference(db, user_id=uuid.uuid4(), counterparty="cp@x.com") == FollowupAutoDraft.yes

    def test_specific_row_wins(self):
        from app.models import FollowupAutoDraft
        from app.services.followup.trigger import get_auto_draft_preference
        row = MagicMock()
        row.autoDraft = "no"
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        assert get_auto_draft_preference(db, user_id=uuid.uuid4(), counterparty="cp@x.com") == FollowupAutoDraft.no

    def test_falls_back_to_global_default(self):
        from app.models import FollowupAutoDraft
        from app.services.followup.trigger import get_auto_draft_preference
        default_row = MagicMock()
        default_row.autoDraft = "surface_only"
        db = MagicMock()
        # specific row → None, then __default__ row → surface_only
        db.query.return_value.filter.return_value.first.side_effect = [None, default_row]
        assert get_auto_draft_preference(
            db, user_id=uuid.uuid4(), counterparty="cp@x.com",
        ) == FollowupAutoDraft.surface_only


class TestFallbackDraft:
    def test_fallback_returns_usable_draft(self):
        b = kf.FollowupBriefing(
            expected_actions=["send the signed NDA"], counterparty_name="Sarah",
            counterparty_kind="external", role=None, account_type=None,
            context_label="Acme deal", context_type="deal", context_stage=None,
            tone_level=0, prior_follow_up_label="none", elapsed_desc="3 business days",
            thread_excerpt="",
        )
        r = kf._fallback(b)
        assert r.subject and r.body
        assert "Sarah" in r.body
        assert r.source == "fallback"


class TestUserIdentityInDraft:
    """Ticket 4: the model must write as the user ("my question"), never "Maya's question"."""

    def test_prompt_names_the_user_and_labels_their_messages(self, monkeypatch):
        from app.services.followup.draft_generator import format_thread_excerpt
        from app.services.followup.kit_followup_prompts import KIT_FOLLOWUP_PROMPT_VERSION

        seen = {}
        monkeypatch.setattr(kf, "_call_gemini_with_timeout",
                            lambda prompt: seen.setdefault("prompt", prompt) and '{"subject": "Re: fee", "body": "Hi Nikolay, any news on my question?"}')
        excerpt = format_thread_excerpt(
            {"messages": [
                {"isFromUser": True, "from": {"name": "Maya Patel"}, "body": "Could you confirm the card fee?"},
                {"isFromUser": False, "from": {"name": "Nikolay"}, "body": "Checking."},
            ]},
            floor=5,
        )
        assert excerpt.startswith("[You] Could you confirm")
        b = kf.FollowupBriefing(
            expected_actions=["confirm the card fee"], counterparty_name="Nikolay", counterparty_kind="external",
            role=None, account_type=None, context_label="Qdot Labs", context_type="deal", context_stage=None,
            tone_level=0, prior_follow_up_label="none", elapsed_desc="3 business days since detected",
            thread_excerpt=excerpt, user_name="Maya Patel",
        )
        out = kf.generate_followup_draft(b)
        assert out.source == "llm"
        assert "You are writing as Maya Patel (the user)" in seen["prompt"]
        assert "Never refer to the user by name" in seen["prompt"]
        assert KIT_FOLLOWUP_PROMPT_VERSION == "kit_followup_v2"
