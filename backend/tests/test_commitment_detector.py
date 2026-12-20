"""Tests for the commitment detector (Three-Gate Test)."""
import json
from unittest.mock import MagicMock, patch

import pytest

from app.services.detection.commitment_detector import (
    COMMITMENT_DETECTION_PROMPT,
    COUNTERPARTY_EMIT_BLOCK,
    GATE2_SUPPRESSION_BLOCK,
    OUTBOUND_QUESTION_SUPPRESSION_BLOCK,
    _compute_composite_confidence,
    _validate_commitment,
    detect_commitments,
)


class TestOutboundQuestionSuppression:
    """v2.4 (item 8a) — outbound questions/requests directed at the recipient must
    NOT be emitted as user_commitments. These guard that the rule stays wired and is
    feature-gated; the behavioral check is the live eval (outbound_question_eval.json,
    which calls Gemini) and must be run before enabling ENABLE_OUTBOUND_QUESTION_SUPPRESSION."""

    def test_rule_present_in_outbound_block(self):
        assert "OUTBOUND QUESTION SUPPRESSION" in OUTBOUND_QUESTION_SUPPRESSION_BLOCK
        # keeps the genuine self-commitment carve-out so "I'll send X" still emits
        assert "still emitted normally" in OUTBOUND_QUESTION_SUPPRESSION_BLOCK

    def test_outbound_rule_gated_out_of_base_block(self):
        # the outbound rule is a SEPARATE flag-gated block, not baked into the always-on one
        assert "OUTBOUND QUESTION SUPPRESSION" not in GATE2_SUPPRESSION_BLOCK

    def test_inbound_suppression_still_present(self):
        # regression: don't drop the original inbound rule
        assert "GATE 2 INBOUND SUPPRESSION" in GATE2_SUPPRESSION_BLOCK

    def test_suppression_block_injected_into_prompt(self):
        assert "{gate2_suppression_block}" in COMMITMENT_DETECTION_PROMPT

    def test_counterparty_pass_unaffected(self):
        # the rule must not leak into the counterparty-emit block (which intentionally
        # emits what the other side owes the user)
        assert "OUTBOUND QUESTION SUPPRESSION" not in COUNTERPARTY_EMIT_BLOCK


# ============================================================================
# Unit tests for validation/parsing (no LLM calls)
# ============================================================================

class TestCompositeConfidence:

    def test_all_high(self):
        assert _compute_composite_confidence({"action": "high", "actor": "high", "temporal": "high"}) == "high"

    def test_any_low(self):
        assert _compute_composite_confidence({"action": "high", "actor": "low", "temporal": "high"}) == "low"

    def test_mixed_medium(self):
        assert _compute_composite_confidence({"action": "high", "actor": "medium", "temporal": "high"}) == "medium"

    def test_all_medium(self):
        assert _compute_composite_confidence({"action": "medium", "actor": "medium", "temporal": "medium"}) == "medium"

    def test_all_low(self):
        assert _compute_composite_confidence({"action": "low", "actor": "low", "temporal": "low"}) == "low"


class TestValidateCommitment:

    def test_valid_commitment(self):
        raw = {
            "type": "standard",
            "direction": "made",
            "explicit_or_implicit": "explicit",
            "description": "Send final proposal to Acme by Friday EOD",
            "source_text": "Can you send the proposal by Friday?",
            "flags": ["ownership_ambiguity"],
            "confidence": {"action": "high", "actor": "high", "temporal": "high"},
        }
        result = _validate_commitment(raw)
        assert result is not None
        assert result.type == "standard"
        assert result.direction == "made"
        assert result.description == "Send final proposal to Acme by Friday EOD"
        assert result.confidence["composite"] == "high"

    def test_ownership_tag_parsed(self):
        raw = {
            "type": "standard", "direction": "made", "description": "Give Rafael the go-ahead",
            "confidence": {"action": "high", "actor": "high", "temporal": "low"},
            "project_label": "  Migration calculator ", "project_owner": "Rafael Costa",
            "user_is_owner": False, "ownership_confidence": 0.85,
        }
        r = _validate_commitment(raw)
        assert (r.project_label, r.project_owner, r.user_is_owner, r.ownership_confidence) == (
            "Migration calculator", "Rafael Costa", False, 0.85,
        )

    def test_ownership_tag_malformed_or_absent_is_fail_open(self):
        base = {
            "type": "standard", "direction": "made", "description": "Give Rafael the go-ahead",
            "confidence": {"action": "high", "actor": "high", "temporal": "low"},
        }
        r = _validate_commitment({
            **base, "project_label": "", "project_owner": 42,
            "user_is_owner": "yes", "ownership_confidence": "high",
        })
        assert (r.project_label, r.project_owner, r.user_is_owner, r.ownership_confidence) == (
            None, None, None, None,
        )
        assert _validate_commitment({**base, "user_is_owner": True, "ownership_confidence": 1.7}).ownership_confidence == 1.0
        # Absent keys (every pre-v2.9 fixture) → None, never a crash.
        assert _validate_commitment(base).user_is_owner is None

    def test_empty_description_rejected(self):
        raw = {"type": "standard", "description": "", "direction": "made"}
        assert _validate_commitment(raw) is None

    def test_missing_description_rejected(self):
        raw = {"type": "standard", "direction": "made"}
        assert _validate_commitment(raw) is None

    def test_invalid_type_defaults_to_standard(self):
        raw = {"type": "nonexistent", "description": "Do something", "direction": "made"}
        result = _validate_commitment(raw)
        assert result.type == "standard"

    def test_invalid_direction_defaults_to_made(self):
        raw = {"type": "response", "description": "Reply to question", "direction": "invalid"}
        result = _validate_commitment(raw)
        assert result.direction == "made"

    def test_invalid_flags_filtered(self):
        raw = {
            "type": "standard",
            "description": "Do thing",
            "direction": "made",
            "flags": ["ownership_ambiguity", "fake_flag", 123, "low_specificity"],
        }
        result = _validate_commitment(raw)
        assert result.flags == ["ownership_ambiguity", "low_specificity"]

    def test_missing_confidence_defaults_to_medium(self):
        raw = {"type": "standard", "description": "Do thing", "direction": "made"}
        result = _validate_commitment(raw)
        assert result.confidence["action"] == "medium"
        assert result.confidence["actor"] == "medium"
        assert result.confidence["temporal"] == "medium"
        assert result.confidence["composite"] == "medium"

    def test_received_commitment(self):
        raw = {
            "type": "received",
            "direction": "received",
            "explicit_or_implicit": "explicit",
            "description": "Customer will send requirements by Monday",
            "source_text": "I'll have the requirements to you by Monday",
            "confidence": {"action": "high", "actor": "high", "temporal": "high"},
        }
        result = _validate_commitment(raw)
        assert result.type == "received"
        assert result.direction == "received"

    def test_all_commitment_types(self):
        types = ["standard", "response", "received", "dependency", "closure_event",
                 "conditional", "constraint", "meeting_prep", "follow_up_pending"]
        for ctype in types:
            raw = {"type": ctype, "description": f"Test {ctype}", "direction": "made"}
            result = _validate_commitment(raw)
            assert result.type == ctype, f"Failed for type {ctype}"


# ============================================================================
# Integration tests with mocked Gemini
# ============================================================================

class TestDetectCommitments:

    @pytest.mark.asyncio
    async def test_detects_standard_commitment(self):
        """Gemini returns a standard commitment; detector parses it."""
        mock_response = json.dumps({
            "commitments": [
                {
                    "type": "standard",
                    "direction": "made",
                    "explicit_or_implicit": "explicit",
                    "description": "Send updated pricing sheet to Sarah by Friday",
                    "source_text": "Can you send the updated pricing by Friday?",
                    "flags": [],
                    "confidence": {"action": "high", "actor": "high", "temporal": "high"},
                }
            ]
        })

        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text=mock_response)
            result = await detect_commitments(
                content="Can you send the updated pricing by Friday?",
                source_type="Email",
                subject="Re: Pricing",
                from_address="sarah@acme.com",
            )
        assert len(result.commitments) == 1
        assert result.commitments[0].type == "standard"
        assert result.commitments[0].confidence["composite"] == "high"

    @pytest.mark.asyncio
    async def test_detects_multiple_commitments(self):
        mock_response = json.dumps({
            "commitments": [
                {
                    "type": "response",
                    "direction": "made",
                    "explicit_or_implicit": "explicit",
                    "description": "Answer technical question about API limits",
                    "source_text": "What are the API rate limits?",
                    "flags": [],
                    "confidence": {"action": "high", "actor": "high", "temporal": "medium"},
                },
                {
                    "type": "received",
                    "direction": "received",
                    "explicit_or_implicit": "explicit",
                    "description": "Customer will send requirements doc by Monday",
                    "source_text": "I'll send the requirements by Monday",
                    "flags": [],
                    "confidence": {"action": "high", "actor": "high", "temporal": "high"},
                },
            ]
        })

        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text=mock_response)
            result = await detect_commitments(
                content="What are the API rate limits? Also, I'll send the requirements by Monday.",
                source_type="Email",
                subject="Technical Questions",
                from_address="prospect@bigco.com",
            )
        assert len(result.commitments) == 2
        assert result.commitments[0].type == "response"
        assert result.commitments[1].type == "received"

    @pytest.mark.asyncio
    async def test_no_commitments_detected(self):
        mock_response = json.dumps({"commitments": []})

        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text=mock_response)
            result = await detect_commitments(
                content="Thanks for the update! Have a great weekend.",
                source_type="Email",
                subject="Re: Update",
                from_address="colleague@partner.com",
            )
        assert len(result.commitments) == 0

    @pytest.mark.asyncio
    async def test_handles_markdown_wrapped_json(self):
        mock_response = '```json\n{"commitments": [{"type": "standard", "direction": "made", "description": "Review contract", "source_text": "Please review", "confidence": {"action": "high", "actor": "high", "temporal": "medium"}}]}\n```'

        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text=mock_response)
            result = await detect_commitments(
                content="Please review the contract",
                source_type="Email",
                subject="Contract",
                from_address="legal@acme.com",
            )
        assert len(result.commitments) == 1

    @pytest.mark.asyncio
    async def test_handles_invalid_json_gracefully(self):
        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text="This is not JSON at all")
            result = await detect_commitments(
                content="Some email content",
                source_type="Email",
                subject="Test",
                from_address="test@test.com",
            )
        assert len(result.commitments) == 0

    @pytest.mark.asyncio
    async def test_handles_gemini_exception_gracefully(self):
        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.side_effect = Exception("Gemini API error")
            result = await detect_commitments(
                content="Some content",
                source_type="Email",
                subject="Test",
                from_address="test@test.com",
            )
        assert len(result.commitments) == 0

    @pytest.mark.asyncio
    async def test_closure_event_commitment(self):
        mock_response = json.dumps({
            "commitments": [
                {
                    "type": "closure_event",
                    "direction": "received",
                    "explicit_or_implicit": "explicit",
                    "description": "Acme decided to go with competitor for analytics platform",
                    "source_text": "We've decided to go with another vendor",
                    "flags": [],
                    "confidence": {"action": "high", "actor": "high", "temporal": "high"},
                }
            ]
        })

        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text=mock_response)
            result = await detect_commitments(
                content="After careful consideration, we've decided to go with another vendor.",
                source_type="Email",
                subject="Decision Update",
                from_address="buyer@acme.com",
            )
        assert len(result.commitments) == 1
        assert result.commitments[0].type == "closure_event"

    @pytest.mark.asyncio
    async def test_conditional_commitment(self):
        mock_response = json.dumps({
            "commitments": [
                {
                    "type": "conditional",
                    "direction": "made",
                    "explicit_or_implicit": "explicit",
                    "description": "Send SOW once budget is approved",
                    "source_text": "If the budget gets approved, please send the SOW",
                    "flags": [],
                    "confidence": {"action": "high", "actor": "high", "temporal": "medium"},
                }
            ]
        })

        with patch("app.services.detection.commitment_detector._generate") as mock_gen:
            mock_gen.return_value = MagicMock(text=mock_response)
            result = await detect_commitments(
                content="If the budget gets approved, please send the SOW right away.",
                source_type="Email",
                subject="Budget discussion",
                from_address="finance@acme.com",
            )
        assert result.commitments[0].type == "conditional"


# ============================================================================
# Prompt-rendering regression tests for Appendix B (Fixes 1, 2, 3, 4, 5)
# ============================================================================

class TestPromptRendering:
    """Capture the rendered prompt string and assert each new block is present
    with the expected placeholder substitution. Uses a simple sentinel response
    to short-circuit JSON parsing."""

    SENTINEL_JSON = '{"commitments": []}'

    def _captured_prompt(self):
        """Helper: returns a closure that captures the prompt passed to _generate."""
        captured = {}

        def fake_generate(prompt: str):
            captured["prompt"] = prompt
            return MagicMock(text=self.SENTINEL_JSON)

        return fake_generate, captured

    @pytest.mark.asyncio
    async def test_user_block_renders_with_provided_values(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello",
                source_type="Email",
                subject="s",
                from_address="x@y.com",
                user_name="Sebastian Mueller",
                user_email="sebastian@lumen.example",
                user_role="Sales (North America)",
            )
        prompt = captured["prompt"]
        assert "USER (the person we are detecting commitments FOR" in prompt
        assert "Name: Sebastian Mueller" in prompt
        assert "Email: sebastian@lumen.example" in prompt
        assert "Role: Sales (North America)" in prompt

    @pytest.mark.asyncio
    async def test_user_block_falls_back_when_omitted(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        assert "Name: unknown" in prompt
        assert "Email: unknown" in prompt
        assert "Role: user" in prompt

    @pytest.mark.asyncio
    async def test_prior_turn_block_renders_when_present(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="Yes.",
                source_type="Email", subject="Re: Q3", from_address="dana@acme.com",
                prior_turn="From Dana, 2026-04-25:\nCan you confirm the meeting time?",
            )
        prompt = captured["prompt"]
        assert "PRIOR TURN (context only" in prompt
        assert "DO NOT detect commitments from this" in prompt
        assert "From Dana, 2026-04-25" in prompt
        assert "Can you confirm the meeting time?" in prompt

    @pytest.mark.asyncio
    async def test_prior_turn_placeholder_when_none(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        assert "PRIOR TURN (context only" in prompt
        assert "(no prior turn" in prompt

    @pytest.mark.asyncio
    async def test_existing_commitments_block_renders(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
                existing_commitments="- Send Q3 quote (detected)\n- Confirm meeting (pending)",
            )
        prompt = captured["prompt"]
        assert "EXISTING OPEN COMMITMENTS ON THIS THREAD" in prompt
        assert "DO NOT re-detect" in prompt
        assert "Send Q3 quote (detected)" in prompt
        assert "Confirm meeting (pending)" in prompt

    @pytest.mark.asyncio
    async def test_existing_commitments_renders_none_when_empty(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        # The block header is always there; its body says "None" when empty.
        assert "EXISTING OPEN COMMITMENTS ON THIS THREAD" in prompt
        # Find the block and confirm "None" follows it within the next 200 chars
        idx = prompt.index("EXISTING OPEN COMMITMENTS ON THIS THREAD")
        snippet = prompt[idx:idx + 250]
        assert "\nNone\n" in snippet or snippet.endswith("None")

    @pytest.mark.asyncio
    async def test_anti_commitment_rule_b_in_prompt(self):
        """Rule B (third-party-as-actor) example must appear so the LLM knows
        the override semantics."""
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        assert "RULE B" in prompt
        assert "third-party-as-actor" in prompt
        assert "Colin — please grant Maya full PBI access" in prompt

    @pytest.mark.asyncio
    async def test_granularity_rule_in_prompt(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        assert "GRANULARITY:" in prompt
        assert "GROUP-INTO-ONE" in prompt
        assert "KEEP-SEPARATE" in prompt


# ============================================================================
# v2.2 Composition Layer — prompt and validator additions
# ============================================================================

class TestV22ValidatorFields:

    def test_output_class_passthrough_when_valid(self):
        raw = {
            "type": "standard",
            "direction": "made",
            "description": "Send quote",
            "output_class": "user_commitment",
        }
        result = _validate_commitment(raw)
        assert result.output_class == "user_commitment"

    def test_output_class_falls_back_to_type_table_when_invalid(self):
        raw = {
            "type": "received",
            "direction": "received",
            "description": "Customer will send",
            "output_class": "garbage",
        }
        result = _validate_commitment(raw)
        # received maps to counterparty_commitment via TYPE_TO_OUTPUT_CLASS
        assert result.output_class == "counterparty_commitment"

    def test_output_class_falls_back_to_type_table_when_missing(self):
        raw = {"type": "conditional", "direction": "made", "description": "Send SOW if approved"}
        result = _validate_commitment(raw)
        assert result.output_class == "deferred_intent"

    def test_counterparty_fields_passthrough(self):
        raw = {
            "type": "standard",
            "direction": "made",
            "description": "Send Priya the reorder quote",
            "counterparty_name": "Priya Nair",
            "counterparty_email_or_domain": "priya@vector-labs.example",
            "context_label": "Vector Labs",
        }
        result = _validate_commitment(raw)
        assert result.counterparty_name == "Priya Nair"
        assert result.counterparty_email_or_domain == "priya@vector-labs.example"
        assert result.context_label == "Vector Labs"

    def test_relates_to_atomic_index_for_constraint(self):
        raw = {
            "type": "constraint",
            "direction": "made",
            "description": "Hold off sending until reviewed",
            "relates_to_atomic_index": 0,
        }
        result = _validate_commitment(raw, atomic_index=1)
        assert result.relates_to_atomic_index == 0
        assert result.atomic_index == 1

    def test_relates_to_atomic_index_ignores_non_int(self):
        raw = {
            "type": "constraint",
            "direction": "made",
            "description": "Hold off",
            "relates_to_atomic_index": "first",
        }
        result = _validate_commitment(raw)
        assert result.relates_to_atomic_index is None


class TestV22PromptRendering:
    SENTINEL_JSON = '{"commitments": []}'

    def _captured_prompt(self):
        captured = {}

        def fake_generate(prompt: str):
            captured["prompt"] = prompt
            return MagicMock(text=self.SENTINEL_JSON)

        return fake_generate, captured

    @pytest.mark.asyncio
    async def test_output_class_taxonomy_in_prompt(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        assert "USER_COMMITMENT" in prompt
        assert "COUNTERPARTY_COMMITMENT" in prompt
        assert "CONTEXT_EVENT" in prompt
        assert "DEFERRED_INTENT" in prompt
        assert "user_commitment|counterparty_commitment|context_event|deferred_intent" in prompt

    @pytest.mark.asyncio
    async def test_ownership_tag_block_only_when_flag_on(self):
        """v2.9: flag off → rendered prompt is byte-identical to before (no tag block);
        flag on → the block is present in plain inbound AND both counterparty modes."""
        fake_gen, captured = self._captured_prompt()
        kwargs = dict(content="hello", source_type="Email", subject="s", from_address="x@y.com")
        with patch("app.services.detection.commitment_detector.settings.ENABLE_DETECTION_OWNERSHIP_TAG", False), \
             patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(**kwargs)
        off = captured["prompt"]
        assert "PROJECT OWNERSHIP TAG" not in off
        for mode in ({}, {"detect_counterparty": True}, {"detect_outbound_delegation": True}):
            with patch("app.services.detection.commitment_detector.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
                 patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
                await detect_commitments(**kwargs, **mode)
            assert "PROJECT OWNERSHIP TAG" in captured["prompt"], mode
            # The four keys must also appear inside the JSON example, right after is_vague.
            assert '"is_vague": false,\n      "project_label"' in captured["prompt"], mode
            assert '"ownership_confidence": 0.0-1.0' in captured["prompt"], mode
        with patch("app.services.detection.commitment_detector.settings.ENABLE_DETECTION_OWNERSHIP_TAG", False), \
             patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(**kwargs)
        assert captured["prompt"] == off

    @pytest.mark.asyncio
    async def test_dependency_keys_in_json_example_only_with_gate_b_block(self):
        """v2.10: Gate B's keys ride the JSON example exactly when the USER-DEPENDENCY block
        is in the prompt (counterparty + outbound modes, flag on). Plain inbound and flag-off
        prompts never mention them. Ownership keys keep their place right after the anchor."""
        fake_gen, captured = self._captured_prompt()
        kwargs = dict(content="hello", source_type="Email", subject="s", from_address="x@y.com")
        with patch("app.services.detection.commitment_detector.settings.ENABLE_WOO_RESPONSIBILITY_GATE", True), \
             patch("app.services.detection.commitment_detector.settings.ENABLE_DETECTION_OWNERSHIP_TAG", True), \
             patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(**kwargs)
            assert "USER-DEPENDENCY TEST" not in captured["prompt"]
            assert '"user_dependency"' not in captured["prompt"]
            for mode in ({"detect_counterparty": True}, {"detect_outbound_delegation": True}):
                await detect_commitments(**kwargs, **mode)
                p = captured["prompt"]
                assert "USER-DEPENDENCY TEST" in p, mode
                assert p.count('"user_dependency": true|false,') == 1, mode
                # Ownership keys right after is_vague, the Gate B key right after them (it is
                # generated after the model has reasoned about who owns the project).
                assert '"is_vague": false,\n      "project_label"' in p, mode
                assert '"ownership_confidence": 0.0-1.0,\n      "user_dependency": true|false,\n' in p, mode
        with patch("app.services.detection.commitment_detector.settings.ENABLE_WOO_RESPONSIBILITY_GATE", False), \
             patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(**kwargs, detect_outbound_delegation=True)
        assert '"user_dependency"' not in captured["prompt"]

    @pytest.mark.asyncio
    async def test_gate2_inbound_suppression_in_prompt_when_flag_on(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector.settings.ENABLE_COMPOSITION_V22", True), \
             patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
                channel="inbound",
            )
        prompt = captured["prompt"]
        assert "GATE 2 INBOUND SUPPRESSION" in prompt
        assert "DO NOT EMIT" in prompt
        assert "Channel: inbound" in prompt

    @pytest.mark.asyncio
    async def test_gate2_suppression_absent_when_flag_off(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector.settings.ENABLE_COMPOSITION_V22", False), \
             patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
                channel="inbound",
            )
        # The full instruction block (which starts with the opener below) must
        # NOT be present. A backward reference inside the type taxonomy is fine.
        assert "GATE 2 INBOUND SUPPRESSION (v2.2" not in captured["prompt"]
        assert "DO NOT EMIT this atomic" not in captured["prompt"]

    @pytest.mark.asyncio
    async def test_outbound_channel_substituted(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
                channel="outbound",
            )
        assert "Channel: outbound" in captured["prompt"]

    @pytest.mark.asyncio
    async def test_org_domains_rendered_when_provided(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
                user_email="u@togi.io",
                org_domains=["togi.io", "togi.ai"],
            )
        prompt = captured["prompt"]
        assert "USER ORGANIZATION DOMAINS" in prompt
        assert "togi.io, togi.ai" in prompt

    @pytest.mark.asyncio
    async def test_org_domains_fallback_to_user_domain(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
                user_email="me@lumen.example",
            )
        assert "lumen.example" in captured["prompt"]

    @pytest.mark.asyncio
    async def test_constraint_metadata_instruction_in_prompt(self):
        fake_gen, captured = self._captured_prompt()
        with patch("app.services.detection.commitment_detector._generate", side_effect=fake_gen):
            await detect_commitments(
                content="hello", source_type="Email", subject="s", from_address="x@y.com",
            )
        prompt = captured["prompt"]
        assert "NEVER produces a standalone commitment" in prompt
        assert "relates_to_atomic_index" in prompt
        assert "discard the orphan" in prompt


class TestWhyInPrompt:
    """v2.8: every atomic carries a generated `why`; the prompt forbids quoting the email."""

    def test_prompt_requests_why_on_every_atomic(self):
        assert '"why"' in COMMITMENT_DETECTION_PROMPT
        assert "REQUIRED on EVERY atomic" in COMMITMENT_DETECTION_PROMPT
        assert "NEVER copy or lightly paraphrase" in COMMITMENT_DETECTION_PROMPT
