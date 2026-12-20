"""Persistence helper for ModelInvocation rows.

Called by detect_commitments (and other Gemini call sites) to record
the rendered prompt, raw response, model name, latency, and token counts. Also used
by the replay endpoint to record on-demand A/B runs against alternate models.

Skips persistence when MOCK_GEMINI is set or when db is None (the latter lets unit
tests opt out without monkey-patching).
"""
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ModelInvocation, User

logger = structlog.get_logger()

# Soft cap so a runaway prompt builder can't write a megabyte payload.
PROMPT_TEXT_MAX = 32 * 1024


@dataclass
class GenerateResult:
    """Wraps a Gemini response with the metadata we need to persist."""
    text: str
    latency_ms: int
    model_name: str
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None


@dataclass
class CaptureContext:
    """Bundles the linkage IDs needed to write a ModelInvocation row.

    Pass None to call sites that should skip persistence (unit tests, ad-hoc usage).
    Exactly one of email_processed_id / meeting_processed_id is set for detection
    calls; commitment_id is set for scoring calls.
    """
    db: Session
    user_id: UUID
    email_processed_id: Optional[UUID] = None
    meeting_processed_id: Optional[UUID] = None
    commitment_id: Optional[UUID] = None


def _truncate(s: str, label: str) -> str:
    if len(s) > PROMPT_TEXT_MAX:
        logger.warning(
            "model_invocation text truncated",
            label=label,
            original_length=len(s),
            cap=PROMPT_TEXT_MAX,
        )
        return s[:PROMPT_TEXT_MAX]
    return s


def write_invocation_row(
    db: Optional[Session],
    *,
    user_id: UUID,
    call_site: str,
    prompt_version: str,
    prompt_text: Optional[str],
    response_text: Optional[str],
    model_name: Optional[str],
    latency_ms: Optional[int],
    prompt_tokens: Optional[int] = None,
    response_tokens: Optional[int] = None,
    success: bool = True,
    error_message: Optional[str] = None,
    email_processed_id: Optional[UUID] = None,
    meeting_processed_id: Optional[UUID] = None,
    commitment_id: Optional[UUID] = None,
    run_type: str = "production",
    parent_invocation_id: Optional[UUID] = None,
    triggered_by_user_id: Optional[UUID] = None,
) -> Optional[ModelInvocation]:
    """Persist a single ModelInvocation row. Returns None if skipped."""
    if settings.MOCK_GEMINI:
        return None
    if db is None:
        return None

    # SEC-6: prompt/response text is stored only for users who opted in; others keep
    # the metadata row (latency, tokens, success) with NULL text.
    opted_in = bool(db.query(User.promptCaptureOptIn).filter(User.id == user_id).scalar())
    if not opted_in:
        prompt_text = None
        response_text = None

    row = ModelInvocation(
        userId=user_id,
        callSite=call_site,
        promptVersion=prompt_version,
        promptText=_truncate(prompt_text, "promptText") if prompt_text else None,
        responseText=_truncate(response_text, "responseText") if response_text else None,
        emailProcessedId=email_processed_id,
        meetingProcessedId=meeting_processed_id,
        commitmentId=commitment_id,
        success=success,
        errorMessage=error_message,
        modelName=model_name,
        latencyMs=latency_ms,
        promptTokens=prompt_tokens,
        responseTokens=response_tokens,
        runType=run_type,
        parentInvocationId=parent_invocation_id,
        triggeredByUserId=triggered_by_user_id,
    )
    # Use a savepoint so a failed write rolls back ONLY the invocation row, not the
    # surrounding transaction (which may be holding a half-committed Commitment).
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
        return row
    except Exception as e:
        logger.warning("failed to write model_invocation row", error=str(e), call_site=call_site)
        return None


def link_invocation_to_email(db: Session, invocation_id: Optional[UUID], email_processed_id: UUID) -> None:
    """Back-patch a detection-call invocation row with the EmailProcessed.id once it
    exists. Called from the gmail scanner after the EmailProcessed row is flushed.
    No-op if invocation_id is None (capture skipped or failed)."""
    if invocation_id is None:
        return
    try:
        with db.begin_nested():
            db.query(ModelInvocation).filter(ModelInvocation.id == invocation_id).update(
                {ModelInvocation.emailProcessedId: email_processed_id},
                synchronize_session=False,
            )
    except Exception as e:
        logger.warning("failed to link invocation to email_processed", error=str(e))


def link_invocation_to_meeting(db: Session, invocation_id: Optional[UUID], meeting_processed_id: UUID) -> None:
    """Back-patch a detection-call invocation row with the MeetingProcessed.id once it
    exists. Called from the meeting scanner after the MeetingProcessed row is flushed."""
    if invocation_id is None:
        return
    try:
        with db.begin_nested():
            db.query(ModelInvocation).filter(ModelInvocation.id == invocation_id).update(
                {ModelInvocation.meetingProcessedId: meeting_processed_id},
                synchronize_session=False,
            )
    except Exception as e:
        logger.warning("failed to link invocation to meeting_processed", error=str(e))
