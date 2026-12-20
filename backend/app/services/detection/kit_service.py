"""Kit — generated suggestions for counterparty-closure Channel 1 actions (Spec 4).

Currently: the ball-transfer suggestion. When the user marks a counterparty dependency
"Counterparty fulfilled, now on me", Kit drafts a one-line description for the new USER
commitment from the closing dependency + context + recent thread. The user edits or
accepts. Signal is limited (no triggering inbound), so suggestion quality is modest — a
known risk called out in the spec; we always fall back to a deterministic template.

(Follow-up Execution's draft generation, also "Kit", lands in a separate module in the
Spec 5 build.)
"""
from __future__ import annotations

import re
import threading
from typing import Optional

import structlog

from app.services.ai.gemini import _generate
from app.services.detection.kit_service_prompts import (
    SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE,
)

logger = structlog.get_logger()

MAX_WORDS = 14
KIT_TIMEOUT_SECONDS = 5.0


def _word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", text.strip()) if w])


def _clean(text: str) -> str:
    s = (text or "").strip().strip('"').strip("'").strip()
    s = re.sub(r"^(commitment|task|action|output)\s*:\s*", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()


def _is_valid(text: str) -> bool:
    if not text or "\n" in text or "{" in text or "}" in text:
        return False
    if any(ch in text for ch in ("**", "__", "`", "[")):
        return False
    return _word_count(text) <= MAX_WORDS


def _template_fallback(dependency_action: str, counterparty_name: Optional[str]) -> str:
    who = counterparty_name or "the counterparty"
    base = (dependency_action or "their response").strip()
    return f"Follow up after {who}: {base}"[:160]


def _call_gemini_with_timeout(prompt: str) -> Optional[str]:
    """Run sync _generate in a worker thread with a hard wall-clock timeout."""
    box: dict = {}

    def _runner():
        try:
            box["text"] = _generate(prompt).text
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=KIT_TIMEOUT_SECONDS)
    if t.is_alive():
        logger.warning("kit_ball_transfer_timeout", timeout_s=KIT_TIMEOUT_SECONDS)
        return None
    if "error" in box:
        logger.warning("kit_ball_transfer_error", error=str(box["error"]))
        return None
    return box.get("text")


def suggest_ball_transfer_commitment(
    *,
    dependency_action: str,
    counterparty_name: Optional[str],
    context_name: Optional[str],
    context_type: Optional[str],
    thread_excerpt: str = "",
) -> str:
    """Generate a suggested USER-commitment description for the ball-transfer flow.

    Always returns a usable string — Gemini result on success (validated, one retry),
    otherwise a deterministic template fallback."""
    prompt = SYSTEM_PROMPT + "\n" + USER_PROMPT_TEMPLATE.format(
        context_name=context_name or "(untitled)",
        context_type=context_type or "deal",
        dependency_action=dependency_action or "(unspecified)",
        counterparty_name=counterparty_name or "the counterparty",
        thread_excerpt=(thread_excerpt or "(no recent thread context)")[:2000],
    )
    for attempt in range(2):
        raw = _call_gemini_with_timeout(prompt)
        if raw is None:
            break  # timeout / error → fallback (don't retry unavailability)
        candidate = _clean(raw)
        if _is_valid(candidate):
            return candidate
        logger.info("kit_ball_transfer_invalid_output", attempt=attempt + 1, preview=candidate[:120])
    return _template_fallback(dependency_action, counterparty_name)
