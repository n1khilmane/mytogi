"""Google Gemini AI service — shared LLM plumbing.

Provides `_generate` (raw Gemini call with invocation capture + replay hooks),
`_repair_json`, and `_format_snapshot_for_prompt` (bounded deal-snapshot context
for detection/intelligence prompts).
"""
import json
import re
import time
from typing import Optional

import structlog
from google import genai
from google.genai import types

from app.config import settings
from app.schemas import DealSnapshot
from app.services.ai.invocation_capture import GenerateResult

logger = structlog.get_logger()

# Production model — also the default for replays unless caller overrides.
# gemini-2.5-flash via the google-genai SDK with thinking_budget=0 (set in
# _generate from settings.GEMINI_THINKING_BUDGET). This gives flash-tier
# accuracy on the multi-step detection logic (Gate 2 actor attribution,
# composition granularity) while staying fast — the latency cost was thinking,
# not the model tier. flash-lite was too weak (mis-attributed actors and
# over-split commitments); the old google-generativeai 0.8.6 SDK couldn't
# disable thinking, which is why we migrated SDKs.
DEFAULT_MODEL = 'gemini-2.5-flash'

# Models the feedback dashboard's "Re-run on another model" dropdown is allowed to use.
# Edit this list to add/remove options. Frontend fetches it via /api/feedback/replay/models.
ALLOWED_REPLAY_MODELS = (
    'gemini-2.5-flash',
    'gemini-2.5-pro',
    'gemini-2.5-flash-lite',
    'gemini-1.5-pro',
    'gemini-1.5-flash',
)

# Single google-genai Client. Model name is passed per-call to
# client.models.generate_content (no per-model instances to cache).
if not settings.MOCK_GEMINI:
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
else:
    client = None


# ---------------------------------------------------------------------------
# Mock layer – activated by MOCK_GEMINI=true
# ---------------------------------------------------------------------------

class _MockResponse:
    """Mimics the object returned by genai.GenerativeModel.generate_content."""
    def __init__(self, text: str):
        self.text = text


def _mock_generate(prompt: str) -> _MockResponse:
    """Return deterministic mock responses that exercise the full parsing pipeline."""
    from datetime import datetime, timedelta, timezone

    # Pull the subject out of the prompt so mock data feels contextual
    subject_match = re.search(r'Subject:\s*(.+)', prompt)
    subject = subject_match.group(1).strip() if subject_match else "Deal Discussion"

    # Extract sender info
    from_match = re.search(r'From:\s*(.+)', prompt)
    from_address = from_match.group(1).strip() if from_match else "prospect@company.com"

    # Parse sender name and email
    sender_email = from_address
    sender_name = "Prospect"
    if '<' in from_address:
        name_match = re.match(r'^([^<]+)\s*<([^>]+)>', from_address)
        if name_match:
            sender_name = name_match.group(1).strip().strip('"\'')
            sender_email = name_match.group(2).strip()


    # Detect deadline urgency
    prompt_lower = prompt.lower()
    has_no_deadline = any(phrase in prompt_lower for phrase in [
        "no immediate deadline", "no deadline", "early exploration",
        "just exploring", "not urgent", "no rush", "when you have time"
    ])

    # Detect explicit deadlines and calculate due date
    due_date = None
    if not has_no_deadline:
        if any(phrase in prompt_lower for phrase in ["eod tomorrow", "end of day tomorrow", "by tomorrow"]):
            due_date = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=23, minute=59, second=0).isoformat()
        elif "this week" in prompt_lower or "end of week" in prompt_lower:
            # Calculate days until Friday
            today = datetime.now(timezone.utc)
            days_until_friday = (4 - today.weekday()) % 7
            if days_until_friday == 0:
                days_until_friday = 7
            due_date = (today + timedelta(days=days_until_friday)).replace(hour=23, minute=59, second=0).isoformat()
        elif "today" in prompt_lower or "asap" in prompt_lower:
            due_date = datetime.now(timezone.utc).replace(hour=23, minute=59, second=0).isoformat()
        elif not has_no_deadline:
            # Default: 2-3 days for standard follow-ups
            due_date = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=23, minute=59, second=0).isoformat()

    if "SIGNAL TYPES TO DETECT" in prompt:
        # --- Signal extraction response ---
        # Determine appropriate signals based on content
        signals = []

        if not has_no_deadline:
            # Only add deadline/urgency signals if actually present
            signals.extend([
                {
                    "type": "direct_question",
                    "confidence": 0.9,
                    "detail": f"Prospect asked a direct question about '{subject}'",
                    "source_quote": "When can we get started on this?"
                },
                {
                    "type": "buying_signal",
                    "confidence": 0.72,
                    "detail": "Prospect wants to discuss next steps and timeline",
                    "source_quote": "Let's move forward with the proposal"
                }
            ])

        signals.append({
            "type": "information_request",
            "confidence": 0.85,
            "detail": "Prospect requesting details about solution capabilities",
            "source_quote": "wanted to understand what your solution covers"
        })

        mock_data = {
            "signals": signals,
            "snapshotDelta": {
                "healthScoreChange": 5 if not has_no_deadline else 0,
                "healthTrendChange": "improving" if not has_no_deadline else "stable",
                "newRiskFactors": [],
                "newPositiveSignals": [
                    {"type": "engagement", "detail": "Active communication from prospect"}
                ],
                "newStakeholders": [
                    {
                        "email": sender_email,
                        "name": sender_name,
                        "role": "Unknown",
                        "power": "unknown",
                        "sentiment": "positive" if not has_no_deadline else "neutral"
                    }
                ],
                "stakeholderUpdates": {
                    sender_email: {
                        "sentiment": "positive" if "thanks" in prompt_lower else "neutral"
                    }
                },
                "sentimentChange": 0.1,
                "competitorsMentioned": []
            },
            "taskCandidates": [
                {
                    "title": f"Reply to {sender_name} about {subject}",
                    "description": f"{'The prospect is in early exploration — responding keeps you top of mind and demonstrates responsiveness. A same-day reply sets the tone for the relationship before competitors engage.' if has_no_deadline else 'The prospect is actively evaluating and needs your response to move forward. Delaying beyond their stated deadline risks being deprioritized in favor of a faster-responding competitor.'}",
                    "suggestedDueDate": due_date,
                    "relevantSignals": list(range(len(signals))),
                    "contextReasoning": "Unanswered prospect inquiry stalls deal momentum and signals low responsiveness." if has_no_deadline else "Prospect has a deadline; late response may eliminate you from their evaluation."
                },
                {
                    "title": f"Update deal notes after {sender_name}'s email",
                    "description": "Logging key points from this email keeps your deal context current for the next interaction. Stale notes lead to repetitive questions that erode prospect confidence.",
                    "suggestedDueDate": None,
                    "relevantSignals": [len(signals) - 1] if signals else [],
                    "contextReasoning": "Current deal notes ensure the next touchpoint builds on prior context rather than starting over."
                }
            ],
            "threadSummary": f"Thread '{subject}': prospect inquiring about solution capabilities.",
            "pendingAction": "Reply with requested information."
        }
        return _MockResponse(json.dumps(mock_data))

    elif "extract actionable items" in prompt.lower() or "extract action items" in prompt.lower():
        # --- Legacy action-item extraction response ---
        mock_data = [
            {
                "title": f"Follow up on: {subject}",
                "description": "Address the items raised and send any requested details.",
                "priority": "high",
                "estimatedMinutes": 15,
                "isQuickTask": False,
                "suggestedStatus": "needs_attention",
                "suggestedDueDate": "2026-02-06T00:00:00Z",
                "contextReasoning": "Prospect is actively engaged; timely response preserves deal momentum"
            },
            {
                "title": "Prepare proposal update",
                "description": "Revise the proposal based on the latest discussion.",
                "priority": "medium",
                "estimatedMinutes": 30,
                "isQuickTask": False,
                "suggestedStatus": "pending",
                "suggestedDueDate": "2026-02-08T00:00:00Z",
                "contextReasoning": "Prospect indicated interest in moving to proposal stage"
            }
        ]
        return _MockResponse(json.dumps(mock_data))

    else:
        # --- Context reasoning / fallback ---
        return _MockResponse(
            "This task is prioritized based on deal urgency and active prospect engagement."
        )


# ---------------------------------------------------------------------------

def _generate(prompt: str, model_name: Optional[str] = None) -> GenerateResult:
    """Call generate_content with retry on 429 (rate limit).

    Returns a GenerateResult wrapper carrying the response text plus the metadata
    needed for ModelInvocation persistence (latency, model name, optional token
    counts). The wrapper exposes `.text` so existing callers keep working unchanged.

    `model_name` overrides the default model — used by the feedback-dashboard replay
    flow to A/B against alternate Gemini variants.

    Runs gemini-2.5-flash with thinking_budget from settings.GEMINI_THINKING_BUDGET
    (default 0 = thinking off). Thinking-off keeps flash fast while preserving its
    accuracy on the multi-step detection logic.
    """
    chosen = model_name or DEFAULT_MODEL

    if settings.MOCK_GEMINI:
        logger.info("[MOCK] Gemini API mocked — returning fake response")
        mock = _mock_generate(prompt)
        return GenerateResult(text=mock.text, latency_ms=0, model_name=chosen)

    config = types.GenerateContentConfig(
        temperature=settings.GEMINI_TEMPERATURE,
        thinking_config=types.ThinkingConfig(
            thinking_budget=settings.GEMINI_THINKING_BUDGET,
        ),
    )
    start = time.monotonic()
    for attempt in range(3):
        try:
            raw = client.models.generate_content(
                model=chosen,
                contents=prompt,
                config=config,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            prompt_tokens, response_tokens = _extract_token_counts(raw)
            return GenerateResult(
                text=raw.text,
                latency_ms=latency_ms,
                model_name=chosen,
                prompt_tokens=prompt_tokens,
                response_tokens=response_tokens,
            )
        except Exception as e:
            if '429' in str(e) and attempt < 2:
                wait = 15 * (attempt + 1)  # 15s, 30s
                logger.warning("Gemini rate-limited, retrying", wait_seconds=wait, attempt=attempt + 1)
                time.sleep(wait)
                continue
            raise


def _extract_token_counts(response) -> tuple[Optional[int], Optional[int]]:
    """Best-effort token-count extraction from a genai response. The exact path
    differs across SDK versions; return (None, None) if unavailable."""
    try:
        meta = getattr(response, 'usage_metadata', None)
        if meta is None:
            return None, None
        return (
            getattr(meta, 'prompt_token_count', None),
            getattr(meta, 'candidates_token_count', None),
        )
    except Exception:
        return None, None


def _repair_json(json_str: str) -> str:
    """
    Attempt to repair common JSON formatting issues that LLMs sometimes produce.

    Common issues:
    - Comments like "TypeOf Date:" or "// comment"
    - Extra text between fields
    - Missing commas
    """
    # Remove common comment patterns that break JSON
    patterns = [
        r'TypeOf Date:\s*"[^"]*"\s*',  # Remove "TypeOf Date: ..."
        r'//[^\n]*\n',  # Remove // comments
        r'/\*.*?\*/',  # Remove /* */ comments
    ]

    for pattern in patterns:
        json_str = re.sub(pattern, '', json_str, flags=re.DOTALL)

    # Remove extra whitespace
    json_str = re.sub(r'\s+', ' ', json_str)

    return json_str.strip()


def _format_snapshot_for_prompt(snapshot: DealSnapshot) -> str:
    """Format a snapshot into a concise context string for the prompt."""
    from datetime import datetime, timezone

    parts = [
        f"Deal: {snapshot.deal.name}",
        f"Value: ${snapshot.deal.value:,.0f}" if snapshot.deal.value else "Value: Unknown",
        f"Stage: {snapshot.deal.stage}" if snapshot.deal.stage else "Stage: Unknown",
        f"Health: {snapshot.health.score}/100 ({snapshot.health.trend})",
    ]

    # Days in current stage (staleness indicator)
    if snapshot.deal.daysInCurrentStage > 7:
        parts.append(f"Days in stage: {snapshot.deal.daysInCurrentStage}")

    if snapshot.stakeholders:
        now = datetime.now(timezone.utc)
        stakeholder_parts = []
        for s in snapshot.stakeholders[:3]:
            label = f"{s.name or s.email} ({s.power})"
            # Add recency annotation
            if s.lastContactAt:
                last_aware = s.lastContactAt.replace(tzinfo=timezone.utc) if s.lastContactAt.tzinfo is None else s.lastContactAt
                days_ago = (now - last_aware).days
                if days_ago == 0:
                    label += " [active today]"
                elif days_ago >= 14:
                    label += f" [silent {days_ago}d]"
            stakeholder_parts.append(label)
        parts.append(f"Key contacts: {', '.join(stakeholder_parts)}")

    if snapshot.health.riskFactors:
        risks = ", ".join(r.detail for r in snapshot.health.riskFactors[:2])
        parts.append(f"Risks: {risks}")

    # Competitors mentioned
    if snapshot.deal.competitorsMentioned:
        parts.append(f"Competitors: {', '.join(snapshot.deal.competitorsMentioned[:3])}")

    if snapshot.threads.active:
        thread_parts = []
        for t in snapshot.threads.active[:2]:
            thread_label = t.subject
            if t.pendingAction:
                thread_label += f" [pending: {t.pendingAction}]"
            thread_parts.append(thread_label)
        parts.append(f"Active threads: {', '.join(thread_parts)}")

    if snapshot.openTasks:
        tasks = ", ".join(f"{t.title} ({t.priority})" for t in snapshot.openTasks[:3])
        parts.append(f"Open tasks: {tasks}")

    return "\n".join(parts)
