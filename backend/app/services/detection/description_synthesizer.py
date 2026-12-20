"""v2.2 §3.5 — Composed-commitment description synthesizer.

Called by the Composition Layer when a group of >= 2 user_commitment atomics is
ready to write. Produces a one-line, <=12-word description.

Layers:
  1. Cache lookup (SHA-256 keyed, 24h TTL — see app.services.intelligence.llm_cache)
  2. Gemini call with the system + user prompts from spec §3.5
  3. Output validation; one retry on validation failure
  4. Template fallback "Respond to {name} (multiple items)" on second-failure /
     LLM error / timeout. Logs composition_description_fallback at the caller.

The cache key is SHA-256(sorted(atomic.description) + counterparty_id +
composed_type), per spec. Direction is constant in user_commitment outputs for
this revision and is excluded from the hash.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import List, Optional

import structlog
from sqlalchemy.orm import Session

from app.services.ai.gemini import DEFAULT_MODEL, _generate
from app.services.detection.commitment_detector import DetectedCommitment
from app.services.detection.description_synthesizer_prompts import (
    COUNTERPARTY_SYSTEM_PROMPT,
    DESCRIPTION_PROMPT_VERSION,
    SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE,
)
from app.services.intelligence import llm_cache

logger = structlog.get_logger()

MAX_WORDS = 12
SYNTH_TIMEOUT_SECONDS = 5.0


@dataclass
class DescriptionResult:
    description: str
    source: str  # 'cache' | 'llm' | 'fallback'
    model_name: Optional[str] = None


def _word_count(text: str) -> int:
    """Spec §3.5: 'max 12 words'. Count whitespace-separated tokens after
    stripping trailing punctuation. Pragmatic — matches what a human reviewer
    would call a 'word'."""
    return len([w for w in re.split(r"\s+", text.strip()) if w])


def _is_valid_output(text: str) -> bool:
    """Spec §3.5: reject and retry once if output exceeds 12 words, contains
    newlines or markdown, or contains an un-substituted template variable
    (any '{' or '}' character)."""
    if not text:
        return False
    if "\n" in text:
        return False
    if "{" in text or "}" in text:
        return False
    # Markdown asterisks, underscores used as emphasis, backticks, or links.
    if any(ch in text for ch in ("**", "__", "`", "[")):
        return False
    if _word_count(text) > MAX_WORDS:
        return False
    return True


def _clean(text: str) -> str:
    """Strip leading/trailing whitespace, surrounding quotes, and the
    occasional 'Description:' preamble Gemini likes to add."""
    s = (text or "").strip()
    s = s.strip('"').strip("'").strip()
    # Strip a leading "Description:" or "Output:" preamble.
    s = re.sub(r"^(description|output)\s*:\s*", "", s, flags=re.IGNORECASE)
    # Collapse internal repeated whitespace.
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _template_fallback(counterparty_name: str, framing: str = "user") -> str:
    """Spec §3.5: 'Respond to [counterparty_name] (multiple items)' (user framing),
    or '[name] to respond (multiple items)' (counterparty/WOO framing). Kept under 12
    words for any reasonable name; clamped so long company names don't blow the limit."""
    name = counterparty_name or "team"
    desc = (
        f"{name} to respond (multiple items)" if framing == "counterparty"
        else f"Respond to {name} (multiple items)"
    )
    if _word_count(desc) > MAX_WORDS:
        short = name.split()[0]
        desc = (
            f"{short} to respond (multiple items)" if framing == "counterparty"
            else f"Respond to {short} (multiple items)"
        )
    return desc


def _build_user_prompt(atomics: List[DetectedCommitment], counterparty_name: str) -> str:
    sub_asks = "\n".join(f"- {a.description}" for a in atomics)
    return USER_PROMPT_TEMPLATE.format(
        counterparty_name=counterparty_name,
        sub_asks=sub_asks,
    )


def _call_gemini_with_timeout(prompt: str) -> Optional[str]:
    """Run _generate in a worker thread so we can enforce a hard timeout.
    Returns the response text on success, None on timeout / exception.

    We use a thread + join(timeout) rather than asyncio because _generate is
    sync and may be called from either a sync or async context here (Composition
    Layer can run inside the same async detection flow). A thread is the simplest
    way to bound wall-clock latency without restructuring the caller."""
    box: dict = {}

    def _runner():
        try:
            result = _generate(prompt)
            box["text"] = result.text
            box["model_name"] = result.model_name
        except Exception as exc:
            box["error"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=SYNTH_TIMEOUT_SECONDS)
    if t.is_alive():
        logger.warning("description_synth_timeout", timeout_s=SYNTH_TIMEOUT_SECONDS)
        return None
    if "error" in box:
        logger.warning("description_synth_error", error=str(box["error"]))
        return None
    return box.get("text")


def synthesize_description(
    db: Session,
    user_id,
    atomics: List[DetectedCommitment],
    counterparty_name: str,
    composed_type: str,
    framing: str = "user",
) -> DescriptionResult:
    """Synthesize a composed-commitment description.

    Order of operations:
      1. Cache lookup. Hit -> return immediately.
      2. Gemini call. Validate; one retry on invalid output.
      3. On second invalid output, LLM exception, or >5s timeout -> template fallback.

    Args:
        db: SQLAlchemy session (for cache reads/writes).
        user_id: For telemetry; not part of the cache key (cache is per-content
            not per-user; same atomics + counterparty + type yields same output).
        atomics: The atomics being composed (>= 2).
        counterparty_name: Resolved counterparty (may be "__internal__"
            sentinel; cleaned up to "team" for the template fallback).
        composed_type: CommitmentType value of the composed row.
    """
    # Cache key components — spec §3.5
    sorted_descs = sorted(a.description for a in atomics)
    counterparty_id = counterparty_name or "__no_counterparty__"
    cache_key = llm_cache.build_key(
        DESCRIPTION_PROMPT_VERSION,
        *sorted_descs,
        counterparty_id,
        composed_type,
        framing,   # user vs counterparty framing must not share cache entries
    )

    # 1. Cache lookup
    cached = llm_cache.get(db, cache_key)
    if cached is not None:
        return DescriptionResult(description=cached, source="cache", model_name=None)

    # 2. Gemini call + one retry
    system_prompt = COUNTERPARTY_SYSTEM_PROMPT if framing == "counterparty" else SYSTEM_PROMPT
    full_prompt = system_prompt + "\n" + _build_user_prompt(atomics, counterparty_name)

    for attempt in range(2):
        raw = _call_gemini_with_timeout(full_prompt)
        if raw is None:
            # Timeout or exception. Don't retry on timeout (retry is for
            # validation failures, not LLM unavailability) — skip straight to fallback.
            break
        candidate = _clean(raw)
        if _is_valid_output(candidate):
            try:
                llm_cache.put(
                    db, cache_key, candidate,
                    model_name=DEFAULT_MODEL,
                    prompt_version=DESCRIPTION_PROMPT_VERSION,
                )
            except Exception as exc:
                # Cache write failure shouldn't fail the synthesis path.
                logger.warning("description_cache_write_failed", error=str(exc))
            return DescriptionResult(description=candidate, source="llm", model_name=DEFAULT_MODEL)
        logger.info(
            "description_synth_invalid_output_retrying" if attempt == 0 else
            "description_synth_invalid_output_falling_back",
            attempt=attempt + 1,
            preview=candidate[:120],
        )

    # 3. Template fallback. Caller (composition_layer.compose_and_persist) logs
    # the composition_description_fallback event.
    fallback = _template_fallback(counterparty_name, framing)
    return DescriptionResult(description=fallback, source="fallback", model_name=None)
