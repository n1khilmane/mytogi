"""Completion classifier — Gemini-based judgment of whether an email fulfils
an open user commitment.

Two channels share this classifier:
  - Ch2 (outbound match): the user sent an email; does it fulfil the commitment?
  - Ch3 (inbound implicit): a counterparty reply implies the user has already
    fulfilled the commitment ("thanks for the deck").

Output shape:
  {
    "match_confidence": 0.0..1.0,
    "coverage": "full" | "partial" | "none",   # always returned, but only Ch2
                                               # routes on it; Ch3 ignores it
    "reasoning": "..."                          # 1-3 sentences, surfaced in UI
  }

Adversarial cases baked into the prompt (spec §Edge Cases):
  - Symbolic compliance: "I'll send it tomorrow" → NOT fulfilment (acknowledgment)
  - Status update without delivery: "still working on it" → NOT fulfilment
  - Wrong deliverable: "here's the Q2 quote" when the ask was Q3 → coverage=none
"""
import json
import re
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

import structlog

from app.services.ai.gemini import _generate, _repair_json
from app.services.ai.invocation_capture import CaptureContext, write_invocation_row
from app.services.detection.completion_detector_prompts import (
    COMPLETION_DETECTION_PROMPT,
    COMPLETION_DETECTION_PROMPT_VERSION,
)

logger = structlog.get_logger()


# Appended (post-format) to the base prompt for INBOUND emails when
# ENABLE_COMPLETION_CANCELLATION is on. Adds a "no longer needed" signal distinct
# from fulfillment. Plain string (no .format placeholders) so it can use literal braces.
COMPLETION_CANCELLATION_BLOCK = """

ADDITIONAL SIGNAL — "NO LONGER NEEDED" (this INBOUND email only):
Besides match_confidence (did the user DO it?), also judge whether this inbound email says the commitment's deliverable is NO LONGER NEEDED / cancelled / should be disregarded — i.e. the counterparty is WITHDRAWING the ask, NOT confirming the user did it. Add one field to your JSON:
  "cancellation_confidence": 0.0-1.0
- 0.85+ : the counterparty clearly withdraws or cancels the ask — "we no longer need X from you", "please disregard my earlier request", "we've decided to handle it internally, no action needed on your end", "never mind, we sorted it ourselves".
- 0.40-0.64 : hints the ask may be moot, but not explicit.
- 0.0 : no withdrawal. A status update, a nudge ("any update on X?"), a thank-you, or the user having done it are ALL 0.0 here.
cancellation_confidence and match_confidence are INDEPENDENT — a withdrawal is not a fulfillment. Only raise it when the counterparty is calling OFF the specific open commitment above, not merely changing an unrelated detail.

Return cancellation_confidence in the SAME JSON object, e.g.:
{"match_confidence": 0.05, "coverage": "none", "cancellation_confidence": 0.9, "reasoning": "Marlene wrote 'we currently do not need any labor law documents' — the ask is withdrawn."}
"""


# Appended (post-format) when ENABLE_COMPLETION_THIRD_PARTY is on and the inbound sender is a
# third party (neither the user nor a listed holder). Placeholders are substituted with
# str.replace — the block must stay free of .format braces. Examples are emission-neutral:
# one delivery, one non-delivery.
COMPLETION_THIRD_PARTY_BLOCK = """

THIRD-PARTY SENDER (overrides the CHANNEL line above for THIS email):
The sender is NOT the user and NOT one of the commitment's listed holders.
  Sender role: third_party — relation to the user: <<SENDER_RELATION>> (same_org_as_user | same_domain_as_counterparty | other)
  The user (who made the commitment): <<USER_IDENTITY>>
Two cases:
  - same_domain_as_counterparty: the sender is on the counterparty's side. Their acknowledgement that the user's deliverable was RECEIVED counts exactly like example E. Them delivering something themselves does NOT fulfil the user's commitment.
  - same_org_as_user / other: judge whether THIS email shows that someone else already delivered what the user committed to, in this thread. Score high ONLY if the email itself performs or unambiguously confirms the specific deliverable (attached, sent, done, booked, paid) and it is the one named in the commitment — not merely the same topic. Promising to do it, asking about it, or acknowledging it is NOT fulfilment; an unrelated person commenting on the thread is NOT fulfilment.
coverage stays "none" (inbound), as the base rules say.

I) ANOTHER PERSON DELIVERED (high confidence):
   Commitment: "Send Nikolay the revised quote"
   Inbound from the user's colleague on the thread: "Hi Nikolay, attached is the revised quote."
   → match_confidence ~0.90, coverage "none".

J) THIRD PARTY ONLY ACKNOWLEDGES OR DEFERS (low confidence):
   Same commitment. Inbound from a colleague: "Thanks all — looping in finance, we will get the quote over next week."
   → match_confidence ~0.10, coverage "none".
"""
COMPLETION_THIRD_PARTY_VERSION_SUFFIX = "_thirdparty"


def _prompt_blocks(channel: str, sender_role: str) -> tuple[bool, bool]:
    """(third_party_block, cancellation_block): the ONE place that decides which blocks are
    appended; the recorded version is derived from the same answer. A third-party call never
    carries the cancellation block (routing ignores cancellation for third parties)."""
    from app.config import settings as _settings
    inbound = channel == "inbound_implicit"
    third = inbound and sender_role == "third_party" and _settings.ENABLE_COMPLETION_THIRD_PARTY
    cancel = inbound and not third and _settings.ENABLE_COMPLETION_CANCELLATION
    return third, cancel


def completion_prompt_version(*, channel: str, sender_role: str = "counterparty") -> str:
    """The version string recorded on model_invocations for the blocks `_prompt_blocks` appends."""
    third, cancel = _prompt_blocks(channel, sender_role)
    return COMPLETION_DETECTION_PROMPT_VERSION + (COMPLETION_THIRD_PARTY_VERSION_SUFFIX if third else "") + ("_cancel" if cancel else "")


@dataclass
class CompletionDetectionResult:
    """Output of a single completion classifier call."""
    match_confidence: float
    coverage: str  # "full" | "partial" | "none"
    reasoning: str
    raw_response: Optional[str] = None
    invocation_id: Optional[UUID] = None
    # "No longer needed" signal (ENABLE_COMPLETION_CANCELLATION, inbound_implicit only):
    # the counterparty WITHDREW the ask (moot), distinct from the user fulfilling it.
    cancellation_confidence: float = 0.0


VALID_COVERAGE = {"full", "partial", "none"}


def parse_completion_response(text: str) -> CompletionDetectionResult:
    """Pure parser — extracts the structured result from Gemini's raw text.

    Returns a low-confidence "none" result on any parse failure so callers
    never need to handle exceptions from this layer. The raw text is preserved
    on the result for invocation capture and post-hoc inspection."""
    cleaned = text.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    json_match = re.search(r"\{[\s\S]*\}", cleaned)
    if not json_match:
        return CompletionDetectionResult(
            match_confidence=0.0, coverage="none",
            reasoning="parse_error: no JSON object in response",
            raw_response=cleaned,
        )

    try:
        data = json.loads(_repair_json(json_match.group(0)))
    except json.JSONDecodeError:
        return CompletionDetectionResult(
            match_confidence=0.0, coverage="none",
            reasoning="parse_error: invalid JSON",
            raw_response=cleaned,
        )

    # Confidence — clamp to [0, 1], coerce strings, default to 0.
    raw_conf = data.get("match_confidence", 0.0)
    try:
        confidence = float(raw_conf)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    coverage_raw = data.get("coverage", "none")
    coverage = coverage_raw if coverage_raw in VALID_COVERAGE else "none"

    reasoning = data.get("reasoning") or ""
    if not isinstance(reasoning, str):
        reasoning = str(reasoning)
    reasoning = reasoning.strip()[:2000]

    # "No longer needed" signal — clamp to [0,1], default 0 (absent unless the
    # cancellation block was in the prompt).
    raw_cancel = data.get("cancellation_confidence", 0.0)
    try:
        cancellation_confidence = float(raw_cancel)
    except (TypeError, ValueError):
        cancellation_confidence = 0.0
    cancellation_confidence = max(0.0, min(1.0, cancellation_confidence))

    return CompletionDetectionResult(
        match_confidence=confidence,
        coverage=coverage,
        reasoning=reasoning,
        raw_response=cleaned,
        cancellation_confidence=cancellation_confidence,
    )


def _format_deadline(deadlines: Optional[dict]) -> str:
    """Render commitment.deadlines for the prompt — explicit takes priority."""
    if not deadlines:
        return "(none specified)"
    explicit = deadlines.get("explicit_deadline")
    if explicit:
        return explicit
    implied = deadlines.get("implied_deadline")
    if implied:
        return f"{implied} (implied)"
    return "(none specified)"


def _format_counterparty(name: Optional[str], identifier: Optional[str]) -> str:
    """Render counterparty for the prompt: 'Name (email/domain)'."""
    parts = []
    if name and name != "__internal__":
        parts.append(name)
    if identifier and identifier != "__internal__":
        parts.append(f"({identifier})")
    return " ".join(parts) if parts else "(unspecified)"


async def detect_completion(
    *,
    commitment_title: str,
    commitment_description: str,
    commitment_source_text: Optional[str],
    commitment_deadlines: Optional[dict],
    commitment_counterparty_name: Optional[str],
    commitment_counterparty_id: Optional[str],
    commitment_is_vague: bool,
    email_subject: str,
    email_from: str,
    email_to: str,
    email_body: str,
    prior_turn: Optional[str],
    channel: str,
    capture: Optional[CaptureContext] = None,
    sender_role: str = "counterparty",
    sender_relation: Optional[str] = None,
    user_identity: Optional[str] = None,
) -> CompletionDetectionResult:
    """Run the LLM classifier on a single (commitment, email) pair.

    Every call is captured in model_invocations (when `capture` is provided),
    regardless of outcome — that's how the spec's "training data capture"
    requirement is satisfied. The classifier_invocation row's call_site is
    'detect_completion' and prompt_version is COMPLETION_DETECTION_PROMPT_VERSION.

    Returns a result with match_confidence=0.0 / coverage='none' on any LLM
    error so callers can route the candidate to the same "below threshold"
    bucket. Errors are still recorded in model_invocations with success=false.
    """
    prompt = COMPLETION_DETECTION_PROMPT.format(
        channel=channel,
        commitment_title=commitment_title or commitment_description[:80],
        commitment_description=commitment_description,
        commitment_source_text=commitment_source_text or "(none)",
        commitment_deadline=_format_deadline(commitment_deadlines),
        commitment_counterparty=_format_counterparty(
            commitment_counterparty_name, commitment_counterparty_id,
        ),
        commitment_vague="true" if commitment_is_vague else "false",
        email_subject=email_subject or "(no subject)",
        email_from=email_from or "(unknown)",
        email_to=email_to or "(unknown)",
        email_body=(email_body or "")[:3000],
        prior_turn=prior_turn or "(no prior turn)",
    )

    # "No longer needed" detection — inbound only, flag-gated. Appended post-format
    # (the block has literal braces). Version reflects the block so invocations are
    # distinguishable in training data.
    third, cancel = _prompt_blocks(channel, sender_role)
    if third:
        prompt += (
            COMPLETION_THIRD_PARTY_BLOCK
            .replace("<<SENDER_RELATION>>", sender_relation or "other")
            .replace("<<USER_IDENTITY>>", user_identity or "(unknown)")
        )
    if cancel:
        prompt += COMPLETION_CANCELLATION_BLOCK
    prompt_version = completion_prompt_version(channel=channel, sender_role=sender_role)

    response_text: Optional[str] = None
    success = True
    error_message: Optional[str] = None
    model_name: Optional[str] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    result: CompletionDetectionResult

    try:
        response = _generate(prompt)
        response_text = response.text
        model_name = response.model_name
        latency_ms = response.latency_ms
        prompt_tokens = response.prompt_tokens
        response_tokens = response.response_tokens
        result = parse_completion_response(response_text)
        logger.info(
            "completion_classifier_result",
            channel=channel,
            confidence=result.match_confidence,
            coverage=result.coverage,
        )
    except Exception as e:
        success = False
        error_message = str(e)
        logger.error("completion_classifier_error", channel=channel, error=error_message)
        result = CompletionDetectionResult(
            match_confidence=0.0,
            coverage="none",
            reasoning=f"classifier_error: {error_message[:200]}",
            raw_response=response_text,
        )

    if capture is not None:
        row = write_invocation_row(
            capture.db,
            user_id=capture.user_id,
            call_site="detect_completion",
            prompt_version=prompt_version,
            prompt_text=prompt,
            response_text=response_text,
            model_name=model_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            response_tokens=response_tokens,
            success=success,
            error_message=error_message,
            email_processed_id=capture.email_processed_id,
            commitment_id=capture.commitment_id,
        )
        if row is not None:
            result.invocation_id = row.id

    return result
