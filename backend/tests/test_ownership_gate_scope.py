"""Pure tests (no DB, no Gemini) for Gate C as of Sep 2026:
1. every cached slot is scoped to its project; a user override to its thread / label;
2. the verdict that decides an atomic is written back onto it → Commitment.ownership;
3. Gate C never deletes: an inbound not-owner row is hidden (recoverable), the user's own
   outbound ask is labelled only.
Reproduces prod cases: Maya → Rafael "employee handbook" (not-owner slot leaked across
projects), Jordan → Maya ">160 channels" (owner=True "Conference Selection Workflow"
slot mislabelled the card)."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.detection import counterparty_evaluator as ev
from app.services.detection.ownership_cache import ownership_tag_for_atomic

MOD = "app.services.detection.counterparty_evaluator"


def _ctx(ra=None):
    return SimpleNamespace(id=uuid4(), name="Rafael Costa", type=None, stage=None, responsibilityAssessment=ra)


def _slot(**kw):
    base = dict(
        project_label="Employee Travel Account Setup", project_owner="rafael@acme.com",
        user_is_owner=False, confidence=0.9, reasoning="ops domain",
        evaluatedAt=datetime.now(timezone.utc).isoformat(), source="llm",
    )
    base.update(kw)
    return base


def _atomic(**kw):
    base = dict(
        description="Provide status of the employee handbook project",
        counterparty_email_or_domain="rafael@acme.com", counterparty_name="Rafael Costa",
        context_label="Employee Handbook Project", project_label="Employee Handbook Project",
        project_owner="rafael@acme.com", user_is_owner=False, ownership_confidence=0.85,
        ownership_reasoning=None, ownership_source=None,
        output_class="counterparty_commitment", user_dependency=True,
        confidence={"actor": "high", "action": "high"},
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _row():
    return SimpleNamespace(
        id=uuid4(), primaryContextId=uuid4(), relevanceTier="high", suppressedByGate=None,
        description="Provide status of the employee handbook project",
    )


class TestProjectMatch:
    def test_prod_pairs_do_not_match(self):
        assert ev._project_matches("Employee Travel Account Setup", "Employee Handbook Project") is False
        assert ev._project_matches("LinkedIn Marketing Strategy", "Conference Selection Workflow") is False
        assert ev._project_matches(
            "Conference Selection Workflow", "External positioning of >160 channels synchronized") is False

    def test_same_or_overlapping_labels_match(self):
        assert ev._project_matches("Conference Selection Workflow", "Conference selection workflow") is True
        assert ev._project_matches("Kestrel Photon Counter Ultra deal", "Photon Counter Ultra Inquiry") is True

    def test_unknown_label_matches_old_behaviour(self):
        assert ev._project_matches(None, "X") is True
        assert ev._project_matches("X", "") is True

    def test_every_slot_is_project_scoped(self):
        assert ev._slot_applies(_slot(), "Employee Handbook Project") is False
        assert ev._slot_applies(_slot(), "Employee travel accounts") is True
        # The Jordan case: an owner=True slot about another project no longer applies either.
        assert ev._slot_applies(
            _slot(user_is_owner=True, project_label="Conference Selection Workflow"),
            "External positioning of >160 channels synchronized") is False
        assert ev._slot_applies(_slot(user_is_owner=True), "Employee travel accounts") is True

    def test_override_is_thread_or_label_scoped(self):
        ov = _slot(override="user", source="user", project_label="Better marketing of our products", thread_id="t1")
        assert ev._slot_applies(ov, "Anything Else", thread_id="t1") is True            # same thread
        assert ev._slot_applies(ov, "Anything Else", thread_id="t2") is False           # other thread, other label
        assert ev._slot_applies(ov, "Marketing of our products", thread_id="t2") is True  # label match
        assert ev._slot_applies(ov, "Anything Else") is False                           # thread unknown
        assert ev._slot_applies(_slot(override="user", project_label=None, thread_id=None), "X", thread_id="t1") is False


class TestScopedCacheReuse:
    def test_detection_tag_ignores_not_owner_slot_from_other_project(self):
        db = MagicMock()
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot()}})
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(user_is_owner=True, ownership_confidence=0.9),
            triggering_message_id="m", source="outbound_delegation")
        assert res.user_is_owner is True and res.source == "detection"
        slot = ctx.responsibilityAssessment["ownership"]["rafael@acme.com"]
        assert slot["project_label"] == "Employee Handbook Project" and slot["source"] == "detection"

    def test_detection_tag_reuses_not_owner_slot_on_same_project(self):
        db = MagicMock()
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot(project_label="Employee handbook")}})
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(user_is_owner=True, ownership_confidence=0.8),
            triggering_message_id="m", source="outbound_delegation")
        assert res.user_is_owner is False and res.confidence == 0.9 and res.source == "llm"
        db.add.assert_not_called()

    def test_thomas_case_owner_true_slot_from_other_thread_does_not_decide(self):
        """Prod Sep 17: mpg@ slot "Conference Selection Workflow / owner Jordan / true / 0.9"
        (Sep 16) must not decide — or label — the new ">160 channels / Maya / false" ask."""
        db = MagicMock()
        ctx = _ctx({"ownership": {"mpg@lumen.example": _slot(
            project_label="Conference Selection Workflow", project_owner="jordan@lumen.example",
            user_is_owner=True, confidence=0.9, source="detection")}})
        atomic = _atomic(
            counterparty_email_or_domain="mpg@lumen.example", counterparty_name="Maya",
            project_label="External positioning of >160 channels synchronized",
            context_label="External positioning of >160 channels synchronized",
            project_owner="Maya", user_is_owner=False, ownership_confidence=0.9,
        )
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=atomic, triggering_message_id="m",
            source="outbound_delegation", triggering_thread_id="t-160")
        assert res.user_is_owner is False and res.project_label.startswith("External positioning")
        slot = ctx.responsibilityAssessment["ownership"]["mpg@lumen.example"]
        assert slot["project_label"].startswith("External positioning") and slot["project_owner"] == "Maya"

    def test_override_for_this_thread_wins_other_thread_is_ignored_but_kept(self):
        db = MagicMock()
        ov = _slot(override="user", source="user", project_label="Better marketing", thread_id="t1")
        ctx = _ctx({"ownership": {"rafael@acme.com": dict(ov)}})
        # Same thread → None: the caller's cache read honours the user's correction.
        assert ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(user_is_owner=True, ownership_confidence=0.9),
            triggering_message_id="m", source="inbound_holding_bucket", triggering_thread_id="t1") is None
        db.add.assert_not_called()
        # Another thread → the tag decides this atomic; the override slot is never overwritten.
        res = ev.record_detection_ownership_tag(
            db, user_id=1, context=ctx, atomic=_atomic(user_is_owner=True, ownership_confidence=0.9),
            triggering_message_id="m", source="inbound_holding_bucket", triggering_thread_id="t2")
        assert res is not None and res.user_is_owner is True
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"] == ov
        db.add.assert_called_once()

    def _standalone(self, ctx, label, response_owner, thread_id=None):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        calls = []

        def fake_generate(prompt):
            calls.append(prompt)
            return SimpleNamespace(
                text='{"decision":"user","confidence":0.9,"reasoning":"r","project_label":"%s",'
                     '"project_owner":"x","user_is_owner":%s}' % (label, "true" if response_owner else "false"),
                model_name="fake", latency_ms=1, prompt_tokens=1, response_tokens=1,
            )

        with patch(f"{MOD}._generate", fake_generate), \
             patch(f"{MOD}.settings.ENABLE_WOO_RESPONSIBILITY_GATE", True):
            r = asyncio.run(ev.assess_context_responsibility(
                db, user_id="u1", context=ctx, triggering_message_id="m1",
                triggering_message_body="Do you know the status of the handbook?",
                triggering_message_from="me@acme.com", triggering_message_to="rafael@acme.com",
                triggering_message_subject="s", user_name="Me", user_email="me@acme.com",
                org_domains=["acme.com"], capture=None,
                commitment_description="Provide status of the employee handbook",
                commitment_counterparty="rafael@acme.com", commitment_project_label=label,
                commitment_thread_id=thread_id,
            ))
        return r, calls

    def test_standalone_gate_c_reassesses_other_project(self):
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot()}})
        r, calls = self._standalone(ctx, "Employee Handbook Project", response_owner=True)
        assert len(calls) == 1 and r.user_is_owner is True and r.source == "llm"
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"]["project_label"] == "Employee Handbook Project"

    def test_standalone_gate_c_reuses_same_project_without_llm(self):
        ctx = _ctx({"ownership": {"rafael@acme.com": _slot()}})
        r, calls = self._standalone(ctx, "Employee travel account", response_owner=True)
        assert calls == [] and r.user_is_owner is False

    def test_standalone_gate_c_override_other_thread_calls_llm_and_keeps_override(self):
        ov = _slot(override="user", source="user", project_label="Better marketing", thread_id="t1", user_is_owner=False)
        ctx = _ctx({"ownership": {"rafael@acme.com": dict(ov)}})
        r, calls = self._standalone(ctx, "Employee Handbook Project", response_owner=True, thread_id="t2")
        assert len(calls) == 1 and r.user_is_owner is True
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"] == ov   # never overwritten
        r2, calls2 = self._standalone(ctx, "Employee Handbook Project", response_owner=True, thread_id="t1")
        assert calls2 == [] and r2.user_is_owner is False and r2.source == "user"


def _gate_kwargs(ctx, **over):
    kw = dict(
        user_id=1, context=ctx, atomic=_atomic(), triggering_message_id="m",
        triggering_thread_id="t1",
        triggering_message_body="b", triggering_message_from="me@acme.com",
        triggering_message_to="rafael@acme.com", triggering_message_subject="s",
        user_name="Me", user_email="me@acme.com", org_domains=["acme.com"],
        capture=None, triggering_message_cc="", source="outbound_delegation",
    )
    kw.update(over)
    return kw


class TestAssessAtomicOwnership:
    @pytest.mark.asyncio
    async def test_tag_decides_and_is_written_back_onto_the_atomic(self):
        db = MagicMock()
        ctx = _ctx({})
        atomic = _atomic()
        with patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch(f"{MOD}.assess_context_responsibility", new=AsyncMock()) as llm:
            verdict = await ev.assess_atomic_ownership(db, **_gate_kwargs(ctx, atomic=atomic))
        assert verdict.user_is_owner is False and verdict.source == "detection"
        llm.assert_not_called()
        assert ownership_tag_for_atomic(atomic) == {
            "project_label": "Employee Handbook Project", "project_owner": "rafael@acme.com",
            "user_is_owner": False, "confidence": 0.85,
            "reasoning": "detection-emitted ownership tag", "source": "detection",
        }
        # No ownership_gate row here: that is _apply_ownership_gate's job, after persist.
        assert [c.args[0].evaluationDecision for c in db.add.call_args_list] == ["responsibility_gate"]
        assert ctx.responsibilityAssessment["ownership"]["rafael@acme.com"]["user_is_owner"] is False

    @pytest.mark.asyncio
    async def test_standalone_verdict_overwrites_the_raw_tag(self):
        fallback = ev.ResponsibilityResult(
            "other", 0.8, "customer runs it", suppressed=False,
            project_label="Photon Counter Ultra Inquiry", project_owner="Jin", user_is_owner=False, source="llm")
        atomic = _atomic(user_is_owner=None, project_label=None)
        with patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch(f"{MOD}.assess_context_responsibility", new=AsyncMock(return_value=fallback)) as llm:
            verdict = await ev.assess_atomic_ownership(MagicMock(), **_gate_kwargs(_ctx({}), atomic=atomic))
        assert verdict is fallback
        llm.assert_called_once()
        assert llm.call_args.kwargs["commitment_thread_id"] == "t1"
        assert atomic.project_label == "Photon Counter Ultra Inquiry" and atomic.user_is_owner is False
        assert atomic.ownership_source == "llm" and atomic.ownership_reasoning == "customer runs it"

    @pytest.mark.asyncio
    async def test_flag_off_or_no_context_returns_none_and_leaves_the_tag(self):
        atomic = _atomic()
        with patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", False):
            assert await ev.assess_atomic_ownership(MagicMock(), **_gate_kwargs(_ctx({}), atomic=atomic)) is None
        with patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True):
            assert await ev.assess_atomic_ownership(MagicMock(), **_gate_kwargs(None, atomic=atomic)) is None
        assert atomic.ownership_source is None
        assert ownership_tag_for_atomic(atomic)["source"] == "detection"


class TestApplyOwnershipGate:
    def _verdict(self, uio=False, conf=0.9):
        return ev.ResponsibilityResult(
            "user" if uio else "other", conf, "r", suppressed=False,
            project_label="P", project_owner="Rafael", user_is_owner=uio, source="detection")

    def _apply(self, db, row, verdict, hide, source="inbound_holding_bucket"):
        with patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True):
            return ev._apply_ownership_gate(
                db, created=row, verdict=verdict, atomic=_atomic(), user_id=1,
                context_id=row.primaryContextId, triggering_message_id="m", source=source, hide=hide)

    def test_inbound_hides_the_row_recoverably(self):
        db, row = MagicMock(), _row()
        assert self._apply(db, row, self._verdict(), hide=True) is True
        assert row.suppressedByGate == "ownership" and row.relevanceTier == "low_relevance"
        eval_row = db.add.call_args.args[0]
        assert eval_row.evaluationDecision == "ownership_gate" and eval_row.commitmentId == row.id
        assert eval_row.payload["advisory"] is False and eval_row.payload["decided_by"] == "detection"

    def test_hide_false_is_label_only(self):
        db, row = MagicMock(), _row()
        assert self._apply(db, row, self._verdict(), hide=False, source="outbound_delegation") is False
        assert row.suppressedByGate is None and row.relevanceTier == "high"
        assert db.add.call_args.args[0].payload["advisory"] is True

    def test_owner_weak_or_missing_verdict_does_nothing(self):
        for verdict in (None, self._verdict(uio=True), self._verdict(conf=0.5)):
            db, row = MagicMock(), _row()
            assert self._apply(db, row, verdict, hide=True) is False
            db.add.assert_not_called()
            assert row.suppressedByGate is None


class TestPersistCarriesOwnership:
    def _atomic(self, **kw):
        from app.services.detection.commitment_detector import DetectedCommitment
        base = dict(
            type="response", direction="received", explicit_or_implicit="explicit",
            description="Provide context on Edoardo's suggestion", source_text="s", title="t",
            estimated_minutes=15, flags=[], confidence={"actor": "high", "action": "high"},
            output_class="counterparty_commitment", counterparty_name="Maya",
            counterparty_email_or_domain="mpg@lumen.example",
            context_label="External positioning of >160 channels", action_deadline_iso=None,
        )
        base.update(kw)
        return DetectedCommitment(**base)

    def _persist(self, monkeypatch, atomic, db=None):
        from app.models import OutputClass, SignalSourceType
        from app.services.detection import post_processor as pp
        monkeypatch.setattr(pp, "_is_duplicate", lambda *a, **k: False)
        monkeypatch.setattr(pp, "_is_thread_duplicate", lambda *a, **k: False)
        monkeypatch.setattr(pp, "_find_open_counterparty_row", lambda *a, **k: None)
        return pp._persist_single_atomic(
            db or MagicMock(), uuid4(), atomic, output_class=OutputClass.counterparty_commitment,
            src_type=SignalSourceType.email, source_id="m1", context=None, source_ref="subj",
            source_thread_id="t1", source_sender="me@lumen.example", deal_id=None, org_domains=[],
            source_type_raw="email",
        )

    def test_single_atomic_row_stores_the_decided_tag(self, monkeypatch):
        out = self._persist(monkeypatch, self._atomic(
            project_label="External positioning of >160 channels", project_owner="Maya",
            user_is_owner=False, ownership_confidence=0.9,
            ownership_reasoning="detection-emitted ownership tag", ownership_source="detection"))
        assert out.ownership == {
            "project_label": "External positioning of >160 channels", "project_owner": "Maya",
            "user_is_owner": False, "confidence": 0.9,
            "reasoning": "detection-emitted ownership tag", "source": "detection",
        }

    def test_untagged_atomic_is_not_assessed(self, monkeypatch):
        assert self._persist(monkeypatch, self._atomic()).ownership is None

    def test_row_is_flushed_before_any_fk_row_is_added(self, monkeypatch):
        """Prod Sep 22 2026: the Gate C eval row (commitmentId FK) was inserted before the
        commitment because nothing ordered the two tables — every scan of one sent mail
        then failed and re-billed Gemini. The row must be flushed right after it is added."""
        from unittest.mock import call
        db = MagicMock()
        out = self._persist(monkeypatch, self._atomic(), db=db)
        calls = db.mock_calls
        add_idx = max(i for i, c in enumerate(calls) if c == call.add(out))
        assert call.flush() in calls[add_idx + 1:]


class TestOutboundScan:
    async def _scan(self, db, ctx, created, *, dependency_hides=False):
        detect = AsyncMock(return_value=SimpleNamespace(commitments=[_atomic()]))
        with patch(f"{MOD}.settings.ENABLE_OUTBOUND_DELEGATION", True), \
             patch(f"{MOD}.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch(f"{MOD}.settings.ENABLE_WOO_OWNERSHIP_GATE", True), \
             patch("app.services.detection.commitment_detector.detect_commitments", detect), \
             patch("app.services.detection.post_processor._resolve_or_create_context_for_counterparty", return_value=ctx), \
             patch("app.services.detection.post_processor._persist_single_atomic", return_value=created) as persist, \
             patch(f"{MOD}._apply_dependency_gate", return_value=dependency_hides):
            ids = await ev.scan_outbound_for_delegation(
                db, user_id=1, message_id="m1", thread_id="t1", subject="Re: global entry proposal",
                from_address="Me <me@acme.com>", recipient_emails=["maya@acme.com"],
                body="YEs approved", prior_turn="If so, I will move forward with the application.",
                user_name="Me", user_email="me@acme.com", org_domains=["acme.com"], capture=None,
            )
        return ids, persist

    @staticmethod
    def _gate_rows(db):
        return [c.args[0] for c in db.add.call_args_list
                if getattr(c.args[0], "evaluationDecision", None) == "ownership_gate"]

    @pytest.mark.asyncio
    async def test_outbound_scan_persists_then_hides_when_user_not_owner(self):
        """Jordan's Sep 22 2026 card end to end: a confident not-owner tag on the user's
        own sent mail creates the row, labels it, and hides it (recoverable) —
        owner ≠ user → no WOO, the user's own ask included."""
        db, ctx, created = MagicMock(), _ctx({}), _row()
        created.primaryContextId = ctx.id
        ids, persist = await self._scan(db, ctx, created)
        persist.assert_called_once()
        assert ids == []   # hidden rows are not reported as new
        assert persist.call_args.args[2].ownership_source == "detection"   # tag written back before persist
        assert created.suppressedByGate == "ownership" and created.relevanceTier == "low_relevance"
        gate_rows = self._gate_rows(db)
        assert len(gate_rows) == 1 and gate_rows[0].payload["advisory"] is False
        assert gate_rows[0].commitmentId == created.id

    @pytest.mark.asyncio
    async def test_outbound_gate_b_label_wins_over_gate_c(self):
        db, ctx, created = MagicMock(), _ctx({}), _row()
        created.primaryContextId = ctx.id
        created.suppressedByGate = "dependency"   # what the (patched) Gate B would have written
        await self._scan(db, ctx, created, dependency_hides=True)
        assert created.suppressedByGate == "dependency"
        assert self._gate_rows(db) == []
