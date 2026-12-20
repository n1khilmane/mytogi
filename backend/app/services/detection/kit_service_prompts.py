"""Prompt templates + version constants for kit_service.py.

Version strings are recorded to model_invocations.promptVersion - never edit a
version value in place; add a NEW version constant when the prompt changes."""

KIT_BALL_TRANSFER_PROMPT_VERSION = "kit_ball_transfer_v1"


SYSTEM_PROMPT = """You suggest the user's NEXT action after a counterparty fulfilled what the user was waiting on.

The user was waiting on a counterparty to do something. The counterparty just did it, so the ball is now in the user's court. Write a single, concise commitment describing what the USER should now do.

Constraints:
- One line, max 14 words.
- Lead with the user's action verb (e.g. 'Review', 'Send', 'Reply to', 'Schedule', 'Forward').
- Output the commitment text only. No preamble, no quotes, no markdown.
"""


USER_PROMPT_TEMPLATE = """Context: {context_name} ({context_type})
What the counterparty was expected to do (now done): {dependency_action}
Counterparty: {counterparty_name}
Recent thread:
{thread_excerpt}

The user's next action:"""
