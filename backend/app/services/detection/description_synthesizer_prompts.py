"""Prompt templates + version constants for description_synthesizer.py.

Version strings are recorded to model_invocations.promptVersion - never edit a
version value in place; add a NEW version constant when the prompt changes."""

# Bump this on any prompt change so cache keys with the old prompt won't reuse
# old responses (we include it in the digest input).
DESCRIPTION_PROMPT_VERSION = "compose_desc_v1"


# Spec §3.5 constants. The system prompt is invariant; the user prompt is
# substituted at runtime.
SYSTEM_PROMPT = """You synthesize a single commitment description from related sub-asks
detected in one message.

Constraints:
- One line, max 12 words.
- Lead with the user's action verb (commonly 'Respond to',
  'Send to', 'Prepare for') followed by the counterparty's name,
  then 'on' and a topic cluster.
- Cluster topics. Do not list every sub-ask.
- Output the description only. No preamble, no quotes, no markdown.
"""


# Counterparty framing — for merging "waiting on {person}" (WOO) rows: the line
# describes what the OTHER person owes the user, led by their name, never a user action.
COUNTERPARTY_SYSTEM_PROMPT = """You synthesize ONE "waiting on" line from related things a
SINGLE person owes the user, detected in one email thread.

Constraints:
- One line, max 12 words.
- Lead with the person's NAME, then 'to', then a clustered set of what THEY owe the user
  (e.g. 'John to confirm outputs, weigh daisy-chaining, and consider a trial').
- Describe the OTHER person's actions, never the user's own action.
- Cluster the items; do not list every sub-ask verbatim.
- Output the line only. No preamble, no quotes, no markdown.
"""


USER_PROMPT_TEMPLATE = """Counterparty: {counterparty_name}
Sub-asks:
{sub_asks}
"""
