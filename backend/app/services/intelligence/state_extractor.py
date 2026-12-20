"""Rolling deal-intelligence state extractor.

Extracts updates to the rolling deal snapshot, thread memory, and contact
sentiment from a single email or meeting. This is the migration target for
the state-update side of the legacy `extract_signals_from_email` —
the legacy version mixed signal extraction (for AISuggestion priority) with
state updates; this module owns ONLY state updates.

Pipeline placement: runs once per email/meeting after deal linking and
snapshot loading, before the kill filter + commitment detector. Its outputs
feed:
  - snapshot_manager.update_snapshot (rolling DealContext.snapshot JSONB)
  - upsert_thread_summary (per-threadId ThreadSummary row)
  - Contact.sentiment (per-stakeholder)

The detector then reads the updated snapshot via _format_snapshot_for_prompt.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Optional

import structlog

from app.schemas import (
    DealSnapshot,
    SnapshotDelta,
    StateExtractionResult,
)
from app.services.ai.gemini import _format_snapshot_for_prompt, _generate, _repair_json
from app.services.intelligence.state_extractor_prompts import (
    STATE_EXTRACTION_PROMPT,
)

logger = structlog.get_logger()


def _build_snapshot_context(snapshot: Optional[DealSnapshot]) -> str:
    """Render snapshot for the prompt; return placeholder when none."""
    if not snapshot:
        return "No prior deal context available. This may be a new contact."
    try:
        return _format_snapshot_for_prompt(snapshot)
    except Exception as e:
        logger.warning("Failed to format snapshot for state extractor", error=str(e))
        return "Snapshot unavailable."


def _empty_result() -> StateExtractionResult:
    """Safe default when extraction fails — leaves rolling state untouched."""
    return StateExtractionResult(
        snapshotDelta=SnapshotDelta(),
        threadSummary=None,
        pendingAction=None,
    )


async def extract_state_updates(
    content: str,
    subject: str,
    from_address: str,
    snapshot: Optional[DealSnapshot] = None,
    event_type: str = "Email",
) -> StateExtractionResult:
    """Run the state-extractor LLM call and parse its output.

    Returns a `StateExtractionResult` containing only state-update fields.
    Falls back to an empty result on parse/LLM failure so the upstream pipeline
    never breaks because of state-extractor errors.
    """
    if not content or not content.strip():
        return _empty_result()

    current_date = datetime.now(timezone.utc).strftime("%Y-%m-%d (%A)")
    prompt = STATE_EXTRACTION_PROMPT.format(
        current_date=current_date,
        snapshot_context=_build_snapshot_context(snapshot),
        event_type=event_type,
        subject=subject,
        from_address=from_address,
        content=content[:3000],
    )

    try:
        response = _generate(prompt)
        text = (response.text or "").strip()

        # Strip markdown fences if present
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            logger.warning("state_extractor_no_json", response_chars=len(text))
            return _empty_result()

        json_str = _repair_json(match.group(0))
        data = json.loads(json_str)

        return StateExtractionResult(
            snapshotDelta=SnapshotDelta(**(data.get("snapshotDelta") or {})),
            threadSummary=data.get("threadSummary"),
            pendingAction=data.get("pendingAction"),
        )
    except json.JSONDecodeError as e:
        logger.error("state_extractor_json_decode_error", error=type(e).__name__)
        return _empty_result()
    except Exception as e:
        logger.error("state_extractor_failed", error=type(e).__name__)
        return _empty_result()
