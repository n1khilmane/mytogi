"""Tests for commitment_response.to_display_response derivation logic.

Covers deadline extraction, isQuickTask, source-type mapping, constant priority
fields (scoring removed), and fallbacks for nullable fields.
"""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.models import (
    CommitmentDirection,
    CommitmentExplicitness,
    CommitmentStatus,
    CommitmentType,
    PriorityLevel,
    SignalSourceType,
    TaskStatus,
)
from app.services.intelligence.commitment_response import (
    _extract_due_date,
    _ui_source_type,
    to_display_response,
)


def _make_commitment(**overrides):
    """Build a SimpleNamespace mimicking a Commitment SQLAlchemy row.

    Avoids the DB by using attribute access on a plain object — to_display_response
    only reads attributes, never DB.
    """
    defaults = dict(
        id=uuid4(),
        userId=uuid4(),
        primaryContextId=None,
        type=CommitmentType.standard,
        direction=CommitmentDirection.made,
        explicitOrImplicit=CommitmentExplicitness.explicit,
        title="Send proposal",
        description="Send the final proposal to Acme by Friday EOD",
        sourceText="…by Friday EOD",
        flags=None,
        confidence=None,
        status=CommitmentStatus.detected,
        deadlines=None,
        sourceType=SignalSourceType.email,
        sourceId="abc123",
        sourceRef="Acme proposal",
        sourceThreadId="thread_x",
        sourceSender="dana@acme.com",
        estimatedMinutes=None,
        dealId=None,
        acceptedAt=None,
        dismissedAt=None,
        createdAt=datetime(2026, 4, 26, 10, 0, tzinfo=timezone.utc),
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


# ============================================================================
# _extract_due_date
# ============================================================================

class TestExtractDueDate:
    def test_explicit_iso_string(self):
        result = _extract_due_date({"explicit_deadline": "2026-05-01T18:00:00Z"})
        assert result is not None
        assert result.year == 2026 and result.month == 5 and result.day == 1

    def test_implicit_only(self):
        result = _extract_due_date({"implied_deadline": "2026-04-30T09:00:00+00:00"})
        assert result is not None and result.day == 30

    def test_explicit_preferred_over_implicit(self):
        result = _extract_due_date({
            "explicit_deadline": "2026-05-01T00:00:00Z",
            "implied_deadline": "2026-06-01T00:00:00Z",
        })
        assert result.month == 5

    def test_none_input(self):
        assert _extract_due_date(None) is None

    def test_empty_dict(self):
        assert _extract_due_date({}) is None

    def test_invalid_iso_returns_none(self):
        assert _extract_due_date({"explicit_deadline": "not a date"}) is None

    def test_already_datetime(self):
        dt = datetime(2026, 5, 1, tzinfo=timezone.utc)
        assert _extract_due_date({"explicit_deadline": dt}) == dt


# ============================================================================
# _ui_source_type
# ============================================================================

class TestUISourceType:
    def test_email(self):
        assert _ui_source_type(SignalSourceType.email) == "email"

    def test_meeting(self):
        assert _ui_source_type(SignalSourceType.meeting) == "meeting"

    def test_none(self):
        assert _ui_source_type(None) is None


# ============================================================================
# to_display_response (end-to-end)
# ============================================================================

class TestToDisplayResponse:
    def test_basic_mapping(self):
        c = _make_commitment(estimatedMinutes=15)
        r = to_display_response(c)
        assert r.title == "Send proposal"
        assert r.estimatedMinutes == 15
        assert r.isQuickTask is False
        assert r.sourceType == "email"

    def test_priority_fields_are_constants(self):
        # Scoring removed — derived priority fields are fixed (frontends require them).
        r = to_display_response(_make_commitment())
        assert r.suggestedPriority == 50
        assert r.priorityLevel == PriorityLevel.P2
        assert r.suggestedStatus == TaskStatus.pending
        assert r.priorityExplanation == ""

    def test_quick_task_threshold(self):
        c = _make_commitment(estimatedMinutes=2)
        r = to_display_response(c)
        assert r.isQuickTask is True

    def test_estimated_minutes_default_when_null(self):
        c = _make_commitment(estimatedMinutes=None)
        r = to_display_response(c)
        assert r.estimatedMinutes == 15
        assert r.isQuickTask is False

    def test_title_falls_back_to_description(self):
        c = _make_commitment(title="", description="A very long description that is more than eighty characters in length to test truncation properly")
        r = to_display_response(c)
        assert r.title == c.description[:80]
        assert len(r.title) <= 80

    def test_due_date_extracted_from_deadlines(self):
        c = _make_commitment(deadlines={"explicit_deadline": "2026-05-01T12:00:00Z"})
        r = to_display_response(c)
        assert r.suggestedDueDate is not None
        assert r.suggestedDueDate.month == 5

    def test_no_deadline(self):
        c = _make_commitment(deadlines=None)
        r = to_display_response(c)
        assert r.suggestedDueDate is None

    def test_flags_none_becomes_empty_list(self):
        c = _make_commitment(flags=None)
        r = to_display_response(c)
        assert r.flags == []

    def test_flags_passthrough(self):
        c = _make_commitment(flags=["ownership_ambiguity", "low_specificity"])
        r = to_display_response(c)
        assert r.flags == ["ownership_ambiguity", "low_specificity"]

    def test_detection_reasoning_echoed(self):
        # WOO metadata: the generated "why" flows through to the card response.
        c = _make_commitment(detectionReasoning="Dana owes the countersigned MSA before close")
        r = to_display_response(c)
        assert r.detectionReasoning == "Dana owes the countersigned MSA before close"

    def test_detection_reasoning_absent_is_none(self):
        # Older commitments (no rationale captured) → None, not an error.
        c = _make_commitment()  # SimpleNamespace without the attr
        r = to_display_response(c)
        assert r.detectionReasoning is None


class TestWhyParsing:
    """WOO rationale parsing on DetectedCommitment (piggybacks the detection call)."""

    def _raw(self, **over):
        base = {"description": "Send the signed MSA", "output_class": "counterparty_commitment"}
        base.update(over)
        return base

    def test_why_parsed(self):
        from app.services.detection.commitment_detector import _validate_commitment
        c = _validate_commitment(self._raw(why="  Dana owes the MSA  "))
        assert c is not None and c.why == "Dana owes the MSA"  # trimmed

    def test_why_missing_is_none(self):
        from app.services.detection.commitment_detector import _validate_commitment
        c = _validate_commitment(self._raw())
        assert c is not None and c.why is None

    def test_why_nonstring_is_none(self):
        from app.services.detection.commitment_detector import _validate_commitment
        c = _validate_commitment(self._raw(why=123))
        assert c is not None and c.why is None

    def test_why_parsed_for_user_commitment(self):
        # v2.8: the rationale is requested on the user pass too, not only WOO.
        from app.services.detection.commitment_detector import _validate_commitment
        c = _validate_commitment(self._raw(
            output_class="user_commitment",
            why="Jeremie needs a loan unit to validate SNSPDs before the joint offer can move",
        ))
        assert c is not None and c.why.startswith("Jeremie needs a loan unit")
