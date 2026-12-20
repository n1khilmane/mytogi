"""Tests for the state_extractor module — fallback behavior and JSON parsing.

Does NOT make real LLM calls. Mocks _generate to return canned responses
matching the expected schema.
"""
from unittest.mock import MagicMock, patch

import pytest

from app.schemas import SnapshotDelta, StateExtractionResult
from app.services.intelligence.state_extractor import (
    _build_snapshot_context,
    _empty_result,
    extract_state_updates,
)


class TestEmptyResult:
    def test_returns_state_extraction_result(self):
        r = _empty_result()
        assert isinstance(r, StateExtractionResult)
        assert r.threadSummary is None
        assert r.pendingAction is None
        assert isinstance(r.snapshotDelta, SnapshotDelta)
        # Empty arrays / no health changes
        assert r.snapshotDelta.healthScoreChange is None
        assert r.snapshotDelta.newRiskFactors == []
        assert r.snapshotDelta.competitorsMentioned == []


class TestSnapshotContext:
    def test_no_snapshot(self):
        result = _build_snapshot_context(None)
        assert "No prior" in result

    def test_handles_format_failure_gracefully(self):
        # Pass a snapshot that will trip _format_snapshot_for_prompt
        bad = MagicMock()
        # _format_snapshot_for_prompt will hit attribute errors
        with patch(
            "app.services.intelligence.state_extractor._format_snapshot_for_prompt",
            side_effect=Exception("boom"),
        ):
            result = _build_snapshot_context(bad)
        assert "Snapshot unavailable" in result


class TestExtractStateUpdatesFallbacks:
    @pytest.mark.asyncio
    async def test_empty_content_returns_empty(self):
        result = await extract_state_updates(
            content="", subject="", from_address="x@y.com"
        )
        assert isinstance(result, StateExtractionResult)
        assert result.threadSummary is None

    @pytest.mark.asyncio
    async def test_whitespace_only_returns_empty(self):
        result = await extract_state_updates(
            content="   \n\n  ", subject="x", from_address="x@y.com"
        )
        assert result.threadSummary is None

    @pytest.mark.asyncio
    async def test_llm_failure_returns_empty_result(self):
        with patch(
            "app.services.intelligence.state_extractor._generate",
            side_effect=Exception("LLM down"),
        ):
            result = await extract_state_updates(
                content="some real content here that needs extraction",
                subject="hello",
                from_address="dana@acme.com",
            )
        assert isinstance(result, StateExtractionResult)
        assert result.threadSummary is None

    @pytest.mark.asyncio
    async def test_invalid_json_returns_empty_result(self):
        bad_response = MagicMock()
        bad_response.text = "this is not json at all"
        with patch(
            "app.services.intelligence.state_extractor._generate",
            return_value=bad_response,
        ):
            result = await extract_state_updates(
                content="content", subject="s", from_address="a@b.com"
            )
        assert result.threadSummary is None

    @pytest.mark.asyncio
    async def test_valid_json_parsed_correctly(self):
        good_response = MagicMock()
        good_response.text = """
        {
          "snapshotDelta": {
            "healthScoreChange": 5,
            "healthTrendChange": "improving",
            "newRiskFactors": [],
            "newPositiveSignals": [{"type": "buying_signal", "detail": "asked for pricing"}],
            "newStakeholders": [],
            "stakeholderUpdates": {"dana@acme.com": {"sentiment": "positive"}},
            "sentimentChange": 0.1,
            "competitorsMentioned": []
          },
          "threadSummary": "Dana asked for Q3 pricing.",
          "pendingAction": "Send pricing"
        }
        """
        with patch(
            "app.services.intelligence.state_extractor._generate",
            return_value=good_response,
        ):
            result = await extract_state_updates(
                content="content", subject="Q3 pricing", from_address="dana@acme.com"
            )
        assert result.threadSummary == "Dana asked for Q3 pricing."
        assert result.pendingAction == "Send pricing"
        assert result.snapshotDelta.healthScoreChange == 5
        assert result.snapshotDelta.stakeholderUpdates == {"dana@acme.com": {"sentiment": "positive"}}
        assert len(result.snapshotDelta.newPositiveSignals) == 1

    @pytest.mark.asyncio
    async def test_markdown_fence_stripped(self):
        fenced_response = MagicMock()
        fenced_response.text = """```json
        {
          "snapshotDelta": {},
          "threadSummary": "Quick note.",
          "pendingAction": null
        }
        ```"""
        with patch(
            "app.services.intelligence.state_extractor._generate",
            return_value=fenced_response,
        ):
            result = await extract_state_updates(
                content="x", subject="s", from_address="a@b.com"
            )
        assert result.threadSummary == "Quick note."
        assert result.pendingAction is None

    @pytest.mark.asyncio
    async def test_missing_optional_fields(self):
        # snapshotDelta with only some fields set — others should default
        partial_response = MagicMock()
        partial_response.text = """{
          "snapshotDelta": {"competitorsMentioned": ["Acme Inc"]},
          "threadSummary": null,
          "pendingAction": null
        }"""
        with patch(
            "app.services.intelligence.state_extractor._generate",
            return_value=partial_response,
        ):
            result = await extract_state_updates(
                content="x", subject="s", from_address="a@b.com"
            )
        assert result.snapshotDelta.competitorsMentioned == ["Acme Inc"]
        assert result.snapshotDelta.healthScoreChange is None
        assert result.threadSummary is None
