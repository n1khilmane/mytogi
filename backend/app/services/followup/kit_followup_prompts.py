"""Prompt templates + version constants for kit_followup.py.

The version string labels the prompt text (this call site does not write a model_invocations
row yet) - never edit a version value in place; add a NEW version constant when the prompt
changes, so the label can be correlated with draft quality once the row is written."""

KIT_FOLLOWUP_PROMPT_VERSION_V1 = "kit_followup_v1"   # historical: no user identity in the prompt
KIT_FOLLOWUP_PROMPT_VERSION = "kit_followup_v2"      # the user is named and written in the first person


SYSTEM_PROMPT = """You draft a single follow-up email FROM the user TO a counterparty who still owes the user something on a deal/project/program. The user is waiting; the counterparty has not delivered.

Rules:
- Write only the email the user would send. Natural, concise, professional. No placeholders, no "[Name]".
- You write AS the user, in the first person ("I", "my", "we"). The thread marks the user's own messages as [You]. Never refer to the user by name or in the third person — "my question", never "<user's name>'s question".
- One subject line + a short body (2-5 sentences). Reference the specific outstanding item(s).
- Do NOT invent facts not supported by the thread. Do NOT be passive-aggressive.
- Match the requested TONE exactly.

Output STRICT JSON only, no prose, no markdown fences:
{"subject": "...", "body": "..."}"""
