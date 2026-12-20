"""Kit — follow-up email draft generation (Spec 5 — Draft Generation + Tone Progression).

Generates `{subject, body}` for a follow-up to a counterparty who owes the user something.
Tone progresses with the follow-up count and branches on strategic-relationship detection
at level 3+. Always returns a usable draft (deterministic fallback on LLM failure).
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from typing import List, Optional

import structlog

from app.services.ai.gemini import _generate, _repair_json
from app.services.followup.kit_followup_prompts import (
    SYSTEM_PROMPT,
)

logger = structlog.get_logger()
KIT_TIMEOUT_SECONDS = 8.0

# Tone guidance by level (Spec 5 — Tone Progression).
_TONE = {
    0: "TONE: Collegial check-in. Reference the commitment without emphasizing the miss. Open with rapport.",
    1: "TONE: More direct. Reference the commitment and your prior follow-up. Surface the project-level reason for urgency. Open the door to an alternative path.",
}
_STRATEGIC_3 = ("TONE: Strategic relationship (senior leadership / KOL / regulator / sensitive). "
                "Keep it warm and low-pressure — express continued interest and offer to revisit timing. "
                "Do NOT escalate or push.")
_NONSTRATEGIC_3 = ("TONE: This has gone several rounds with no reply. Acknowledge the gap, name the silence "
                   "without accusation, and offer a clear off-ramp.")


@dataclass
class FollowupBriefing:
    expected_actions: List[str]
    counterparty_name: str
    counterparty_kind: Optional[str]            # internal | external
    role: Optional[str]                          # executive | decision_maker | ... | None
    account_type: Optional[str]                  # kol | regulatory_body | ... | None
    context_label: str
    context_type: Optional[str]
    context_stage: Optional[str]
    tone_level: int                              # 0 / 1 / 2+
    prior_follow_up_label: str                   # none | first | second | third+
    elapsed_desc: str
    thread_excerpt: str
    other_deps: List[str] = field(default_factory=list)
    tone_patterns: Optional[str] = None          # best-effort prior-tone hint; may be None
    surface_only: bool = False                   # pref == surface_only (treat as strategic-ish, low pressure)
    user_name: Optional[str] = None              # the sender; the model writes as this person, first person


@dataclass
class FollowupDraftResult:
    subject: str
    body: str
    tone_level: int
    strategic: bool
    source: str                                  # llm | fallback


def is_strategic_relationship(
    *, role: Optional[str], account_type: Optional[str], counterparty_kind: Optional[str],
    surface_only: bool,
) -> bool:
    """Spec 5 strategic-relationship triggers (any one suffices), using the signals that
    actually exist today (role inference + Account.accountType + the auto-draft preference)."""
    r = (role or "").lower()
    senior = r in ("executive", "decision_maker", "senior", "leadership")
    if senior:
        return True
    if (account_type or "").lower() in ("kol", "regulatory_body"):
        return True
    if surface_only:  # pref No/Surface-only is itself a strategic signal per spec
        return True
    if (counterparty_kind or "").lower() == "internal" and senior:
        return True
    return False


def _tone_block(tone_level: int, strategic: bool) -> str:
    if tone_level < 2:
        return _TONE[min(tone_level, 1)]
    # Level 3+ branches. Strategic caps at the level-1 pattern + strategic guidance.
    if strategic:
        return _TONE[1] + "\n" + _STRATEGIC_3
    return _NONSTRATEGIC_3


def _parse_json(text: str) -> Optional[dict]:
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?", "", t).strip()
    t = re.sub(r"```$", "", t).strip()
    for candidate in (t, _repair_json(t)):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, TypeError):
            continue
    return None


def _call_gemini_with_timeout(prompt: str) -> Optional[str]:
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
        logger.warning("kit_followup_timeout")
        return None
    if "error" in box:
        logger.warning("kit_followup_error", error=str(box["error"]))
        return None
    return box.get("text")


def _fallback(b: FollowupBriefing) -> FollowupDraftResult:
    items = "; ".join(b.expected_actions[:3]) or "the item we discussed"
    subject = f"Following up: {b.context_label}"[:120]
    body = (
        f"Hi {b.counterparty_name or 'there'},\n\n"
        f"Just following up on {items}. Let me know where this stands or if anything's blocking it.\n\n"
        f"Thanks!"
    )
    return FollowupDraftResult(subject=subject, body=body, tone_level=b.tone_level,
                               strategic=False, source="fallback")


def generate_followup_draft(b: FollowupBriefing) -> FollowupDraftResult:
    strategic = is_strategic_relationship(
        role=b.role, account_type=b.account_type, counterparty_kind=b.counterparty_kind,
        surface_only=b.surface_only,
    )
    tone = _tone_block(b.tone_level, strategic)
    other = ("\nOther open items with this counterparty: " + "; ".join(b.other_deps)) if b.other_deps else ""
    patterns = (f"\nUser's prior follow-up style with this counterparty: {b.tone_patterns}"
                if b.tone_patterns else "")
    who = f"You are writing as {b.user_name} (the user). Refer to yourself in the first person only.\n" if b.user_name else ""
    prompt = (
        f"{SYSTEM_PROMPT}\n\n{tone}\n\n{who}"
        f"Counterparty: {b.counterparty_name} ({b.counterparty_kind or 'external'}"
        f"{', ' + b.role if b.role else ''})\n"
        f"Context: {b.context_label} — {b.context_type or 'deal'}"
        f"{', stage ' + b.context_stage if b.context_stage else ''}\n"
        f"Prior follow-ups: {b.prior_follow_up_label}. Elapsed: {b.elapsed_desc}.\n"
        f"Outstanding from the counterparty:\n- " + "\n- ".join(b.expected_actions) +
        f"{other}{patterns}\n\n"
        f"Recent thread (oldest→newest):\n{b.thread_excerpt[:4000] or '(no thread history)'}\n\n"
        f"Write the follow-up email as JSON."
    )

    raw = _call_gemini_with_timeout(prompt)
    if raw is not None:
        data = _parse_json(raw)
        if data and isinstance(data.get("subject"), str) and isinstance(data.get("body"), str):
            subj = data["subject"].strip()
            body = data["body"].strip()
            if subj and body:
                return FollowupDraftResult(subject=subj[:200], body=body, tone_level=b.tone_level,
                                           strategic=strategic, source="llm")
        logger.info("kit_followup_invalid_output", preview=(raw or "")[:160])
    return _fallback(b)
