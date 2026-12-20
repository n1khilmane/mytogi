"""Prompt templates + version constants for role_inference.py.

Version strings are recorded to model_invocations.promptVersion - never edit a
version value in place; add a NEW version constant when the prompt changes."""

ROLE_INFERENCE_PROMPT_VERSION = "role_inference_v1"


_PROMPT = """Classify the counterparty's role from their email + the thread.

Counterparty: {name} <{email}>
Recent thread (oldest→newest):
{thread}

Return STRICT JSON only:
{{"role": "executive" | "decision_maker" | "influencer" | "end_user" | "unknown", "confidence": "high" | "medium" | "low"}}

- executive: senior leadership (C-level, VP, founder, partner, director-level decision authority).
- decision_maker: owns the buying/approval decision but not C-level.
- influencer: shapes the decision, not the owner.
- end_user: hands-on user/implementer.
- unknown: not enough signal."""
