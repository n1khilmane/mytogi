"""Unit tests for v2.2 description synthesizer (spec §3.5).

The cache layer is exercised against a mocked Session (no Postgres needed) by
patching llm_cache.get / put.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.detection.commitment_detector import DetectedCommitment
from app.services.detection.description_synthesizer import (
    MAX_WORDS,
    _clean,
    _is_valid_output,
    _template_fallback,
    _word_count,
    synthesize_description,
)


def _atomic(description: str) -> DetectedCommitment:
    return DetectedCommitment(
        type="standard",
        direction="made",
        explicit_or_implicit="explicit",
        description=description,
        source_text=description,
        title=description[:80],
        estimated_minutes=15,
        flags=[],
        confidence={"action": "high", "actor": "high", "temporal": "high", "composite": "high"},
        output_class="user_commitment",
    )


class TestValidation:

    def test_word_count_basic(self):
        assert _word_count("one two three") == 3
        assert _word_count("  spaced  out  ") == 2
        assert _word_count("") == 0

    def test_clean_strips_preamble_and_quotes(self):
        assert _clean('"Send quote"') == "Send quote"
        assert _clean("Description: Send quote") == "Send quote"
        assert _clean("output: Send quote") == "Send quote"

    def test_accepts_well_formed_output(self):
        assert _is_valid_output("Respond to Priya on quote and docs")

    def test_rejects_long_output(self):
        too_long = " ".join(["word"] * (MAX_WORDS + 1))
        assert not _is_valid_output(too_long)

    def test_rejects_newline(self):
        assert not _is_valid_output("Send quote\nand docs")

    def test_rejects_markdown_asterisks(self):
        assert not _is_valid_output("**Send** quote to Priya")

    def test_rejects_backticks(self):
        assert not _is_valid_output("Send `quote` to Priya")

    def test_rejects_unsubstituted_template(self):
        assert not _is_valid_output("Send to {name} the quote")

    def test_rejects_empty(self):
        assert not _is_valid_output("")


class TestTemplateFallback:

    def test_basic_fallback(self):
        assert _template_fallback("Priya") == "Respond to Priya (multiple items)"

    def test_fallback_under_word_limit(self):
        assert _word_count(_template_fallback("Priya")) <= MAX_WORDS

    def test_long_name_truncated_to_first_word(self):
        long_name = "Maximilian Aurelius Constantinopolous Wellington"
        # Even with "Respond to {long} (multiple items)" we should stay under MAX_WORDS
        out = _template_fallback(long_name)
        assert _word_count(out) <= MAX_WORDS

    def test_empty_name_defaults_to_team(self):
        assert _template_fallback("") == "Respond to team (multiple items)"


class TestSynthesizerCacheHit:

    def test_returns_cache_hit_without_calling_llm(self):
        atomics = [_atomic("Send SX-400 quote"), _atomic("Send LX-200 docs")]
        db = MagicMock()

        with patch("app.services.detection.description_synthesizer.llm_cache.get") as mock_get, \
             patch("app.services.detection.description_synthesizer._call_gemini_with_timeout") as mock_call:
            mock_get.return_value = "Respond to Priya on quote and docs"

            result = synthesize_description(
                db=db,
                user_id="user_1",
                atomics=atomics,
                counterparty_name="Priya",
                composed_type="standard",
            )

        assert result.source == "cache"
        assert result.description == "Respond to Priya on quote and docs"
        mock_call.assert_not_called()


class TestSynthesizerLLMSuccess:

    def test_calls_llm_on_cache_miss_and_caches_result(self):
        atomics = [_atomic("Send SX-400 quote"), _atomic("Send LX-200 docs")]
        db = MagicMock()

        with patch("app.services.detection.description_synthesizer.llm_cache.get", return_value=None), \
             patch("app.services.detection.description_synthesizer.llm_cache.put") as mock_put, \
             patch("app.services.detection.description_synthesizer._call_gemini_with_timeout",
                   return_value="Respond to Priya on quote and docs"):
            result = synthesize_description(
                db=db, user_id="u", atomics=atomics,
                counterparty_name="Priya", composed_type="standard",
            )

        assert result.source == "llm"
        assert result.description == "Respond to Priya on quote and docs"
        mock_put.assert_called_once()

    def test_strips_quoted_llm_output(self):
        atomics = [_atomic("a"), _atomic("b")]
        db = MagicMock()
        with patch("app.services.detection.description_synthesizer.llm_cache.get", return_value=None), \
             patch("app.services.detection.description_synthesizer.llm_cache.put"), \
             patch("app.services.detection.description_synthesizer._call_gemini_with_timeout",
                   return_value='"Respond to Priya on the items"'):
            result = synthesize_description(
                db=db, user_id="u", atomics=atomics,
                counterparty_name="Priya", composed_type="standard",
            )
        assert result.description == "Respond to Priya on the items"


class TestSynthesizerRetryAndFallback:

    def test_retries_once_on_invalid_output(self):
        atomics = [_atomic("a"), _atomic("b")]
        db = MagicMock()

        bad_then_good = ["**markdown response**", "Respond to Priya on items"]
        call_log = []

        def fake_call(_prompt):
            return bad_then_good[len(call_log)] if (call_log.append(0) or True) else None  # type: ignore

        # Simpler — use a side_effect list directly.
        with patch("app.services.detection.description_synthesizer.llm_cache.get", return_value=None), \
             patch("app.services.detection.description_synthesizer.llm_cache.put"), \
             patch("app.services.detection.description_synthesizer._call_gemini_with_timeout",
                   side_effect=bad_then_good) as mock_call:
            result = synthesize_description(
                db=db, user_id="u", atomics=atomics,
                counterparty_name="Priya", composed_type="standard",
            )

        assert mock_call.call_count == 2
        assert result.source == "llm"
        assert result.description == "Respond to Priya on items"

    def test_falls_back_after_two_invalid_outputs(self):
        atomics = [_atomic("a"), _atomic("b")]
        db = MagicMock()
        with patch("app.services.detection.description_synthesizer.llm_cache.get", return_value=None), \
             patch("app.services.detection.description_synthesizer.llm_cache.put"), \
             patch("app.services.detection.description_synthesizer._call_gemini_with_timeout",
                   side_effect=["**bad**", "**also bad**"]):
            result = synthesize_description(
                db=db, user_id="u", atomics=atomics,
                counterparty_name="Priya", composed_type="standard",
            )
        assert result.source == "fallback"
        assert result.description == "Respond to Priya (multiple items)"

    def test_falls_back_on_timeout(self):
        atomics = [_atomic("a"), _atomic("b")]
        db = MagicMock()
        with patch("app.services.detection.description_synthesizer.llm_cache.get", return_value=None), \
             patch("app.services.detection.description_synthesizer.llm_cache.put"), \
             patch("app.services.detection.description_synthesizer._call_gemini_with_timeout",
                   return_value=None):
            result = synthesize_description(
                db=db, user_id="u", atomics=atomics,
                counterparty_name="Priya", composed_type="standard",
            )
        assert result.source == "fallback"
        assert result.description == "Respond to Priya (multiple items)"


class TestCacheKey:

    def test_sorted_descriptions_produce_stable_key(self):
        """Same atomics in different order must hit the same cache row."""
        from app.services.detection.description_synthesizer import DESCRIPTION_PROMPT_VERSION
        from app.services.intelligence.llm_cache import build_key

        descs_a = ["Send SX-400 quote", "Send LX-200 docs"]
        descs_b = list(reversed(descs_a))
        k1 = build_key(DESCRIPTION_PROMPT_VERSION, *sorted(descs_a), "Priya", "standard")
        k2 = build_key(DESCRIPTION_PROMPT_VERSION, *sorted(descs_b), "Priya", "standard")
        assert k1 == k2
