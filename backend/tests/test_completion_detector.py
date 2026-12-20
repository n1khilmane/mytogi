"""Tests for the completion classifier (Ch2/Ch3 LLM judge).

Pure-parser tests — no Gemini calls. Mirrors the pattern in
test_commitment_detector.py: covers happy path, malformed JSON, clamping,
invalid coverage values, and the adversarial cases the prompt is designed
to handle.
"""
import json
from unittest.mock import MagicMock, patch

import pytest

from app.services.detection.completion_detector import (
    COMPLETION_DETECTION_PROMPT_VERSION,
    VALID_COVERAGE,
    detect_completion,
    parse_completion_response,
)


class TestParseCompletionResponse:
    def test_happy_path_high_full(self):
        text = json.dumps({
            "match_confidence": 0.92,
            "coverage": "full",
            "reasoning": "Email body contains the Q3 quote as attachment.",
        })
        result = parse_completion_response(text)
        assert result.match_confidence == pytest.approx(0.92)
        assert result.coverage == "full"
        assert "Q3 quote" in result.reasoning

    def test_strips_markdown_fences(self):
        text = "```json\n" + json.dumps({
            "match_confidence": 0.75,
            "coverage": "partial",
            "reasoning": "Spec attached, demo unscheduled",
        }) + "\n```"
        result = parse_completion_response(text)
        assert result.match_confidence == pytest.approx(0.75)
        assert result.coverage == "partial"

    def test_invalid_json_returns_zero_confidence(self):
        result = parse_completion_response("not json at all")
        assert result.match_confidence == 0.0
        assert result.coverage == "none"
        assert "parse_error" in result.reasoning

    def test_no_braces_returns_zero(self):
        result = parse_completion_response("")
        assert result.match_confidence == 0.0
        assert result.coverage == "none"

    def test_clamps_confidence_above_1(self):
        text = json.dumps({
            "match_confidence": 1.7,
            "coverage": "full",
            "reasoning": "ok",
        })
        assert parse_completion_response(text).match_confidence == 1.0

    def test_clamps_confidence_below_0(self):
        text = json.dumps({
            "match_confidence": -0.3,
            "coverage": "none",
            "reasoning": "ok",
        })
        assert parse_completion_response(text).match_confidence == 0.0

    def test_string_confidence_coerced(self):
        text = json.dumps({
            "match_confidence": "0.65",
            "coverage": "full",
            "reasoning": "ok",
        })
        # Strict json would store as string but our parser coerces via float()
        assert parse_completion_response(text).match_confidence == pytest.approx(0.65)

    def test_garbage_confidence_defaults_to_zero(self):
        text = json.dumps({
            "match_confidence": "not a number",
            "coverage": "full",
            "reasoning": "ok",
        })
        assert parse_completion_response(text).match_confidence == 0.0

    def test_invalid_coverage_falls_back_to_none(self):
        text = json.dumps({
            "match_confidence": 0.8,
            "coverage": "complete",  # not a valid value
            "reasoning": "ok",
        })
        result = parse_completion_response(text)
        assert result.coverage == "none"

    def test_missing_reasoning_empty_string(self):
        text = json.dumps({"match_confidence": 0.5, "coverage": "none"})
        assert parse_completion_response(text).reasoning == ""

    def test_reasoning_truncated_to_2000(self):
        text = json.dumps({
            "match_confidence": 0.5,
            "coverage": "none",
            "reasoning": "x" * 3000,
        })
        assert len(parse_completion_response(text).reasoning) == 2000


class TestDetectCompletion:
    """End-to-end with mocked Gemini. Validates the call structure + capture."""

    @pytest.mark.asyncio
    async def test_calls_generate_with_channel_in_prompt(self):
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "match_confidence": 0.9, "coverage": "full", "reasoning": "ok",
        })
        mock_response.model_name = "gemini-test"
        mock_response.latency_ms = 100
        mock_response.prompt_tokens = 200
        mock_response.response_tokens = 50

        with patch(
            "app.services.detection.completion_detector._generate",
            return_value=mock_response,
        ) as mock_gen:
            result = await detect_completion(
                commitment_title="Send Q3 quote",
                commitment_description="Send the Q3 quote",
                commitment_source_text="Please send Q3 quote",
                commitment_deadlines={"explicit_deadline": "2026-06-01"},
                commitment_counterparty_name="Bob",
                commitment_counterparty_id="bob@acme.com",
                commitment_is_vague=False,
                email_subject="Re: Q3 quote",
                email_from="user@togi.com",
                email_to="bob@acme.com",
                email_body="Attached is the Q3 quote.",
                prior_turn="(no prior turn)",
                channel="outbound_match",
                capture=None,
            )
            prompt_arg = mock_gen.call_args[0][0]
            assert "CHANNEL: outbound_match" in prompt_arg
            assert "Send the Q3 quote" in prompt_arg
            assert result.match_confidence == pytest.approx(0.9)
            assert result.coverage == "full"

    @pytest.mark.asyncio
    async def test_gemini_error_returns_zero_confidence(self):
        with patch(
            "app.services.detection.completion_detector._generate",
            side_effect=RuntimeError("API down"),
        ):
            result = await detect_completion(
                commitment_title="Send X", commitment_description="Send X",
                commitment_source_text=None, commitment_deadlines=None,
                commitment_counterparty_name="Bob", commitment_counterparty_id="bob@acme.com",
                commitment_is_vague=False,
                email_subject="re: X", email_from="bob@acme.com",
                email_to="me@togi.com", email_body="thanks",
                prior_turn=None, channel="inbound_implicit", capture=None,
            )
            assert result.match_confidence == 0.0
            assert result.coverage == "none"
            assert "classifier_error" in result.reasoning

    @pytest.mark.asyncio
    async def test_vague_flag_appears_in_prompt(self):
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "match_confidence": 0.7, "coverage": "full", "reasoning": "ok",
        })
        mock_response.model_name = "g"
        mock_response.latency_ms = 1
        mock_response.prompt_tokens = 1
        mock_response.response_tokens = 1
        with patch(
            "app.services.detection.completion_detector._generate",
            return_value=mock_response,
        ) as mock_gen:
            await detect_completion(
                commitment_title="t", commitment_description="d",
                commitment_source_text=None, commitment_deadlines=None,
                commitment_counterparty_name=None, commitment_counterparty_id=None,
                commitment_is_vague=True,
                email_subject="s", email_from="f", email_to="t",
                email_body="b", prior_turn=None,
                channel="outbound_match", capture=None,
            )
            assert "Vague flag: true" in mock_gen.call_args[0][0]


class TestPromptVersion:
    def test_version_constant_set(self):
        # If the prompt ever changes, this constant MUST be bumped — every
        # captured invocation row tags its prompt_version with this value.
        assert COMPLETION_DETECTION_PROMPT_VERSION == "completion_v1"


class TestValidCoverage:
    def test_three_valid_values(self):
        assert VALID_COVERAGE == {"full", "partial", "none"}
