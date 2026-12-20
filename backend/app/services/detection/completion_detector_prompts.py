"""Prompt templates + version constants for completion_detector.py.

Version strings are recorded to model_invocations.promptVersion - never edit a
version value in place; add a NEW version constant when the prompt changes."""

COMPLETION_DETECTION_PROMPT_VERSION = "completion_v1"


COMPLETION_DETECTION_PROMPT = """You are Togi's completion classifier. You judge whether a single email signal fulfils a specific open user commitment.

CHANNEL: {channel}
  - outbound_match: the user sent the email; you decide whether it delivered on the commitment
  - inbound_implicit: a counterparty sent the email; you decide whether their reply implies the user already fulfilled

OPEN COMMITMENT:
Title: {commitment_title}
Description: {commitment_description}
Source quote: {commitment_source_text}
Explicit deadline: {commitment_deadline}
Counterparty: {commitment_counterparty}
Vague flag: {commitment_vague}

EMAIL SIGNAL:
Subject: {email_subject}
From: {email_from}
To: {email_to}
Body:
{email_body}

PRIOR THREAD CONTEXT (most recent first, may be empty):
{prior_turn}

DECISION FRAMEWORK:

1. MATCH CONFIDENCE — 0.0 to 1.0 score that the email fulfils the commitment.
   - 0.85+ : strong, specific fulfilment. Verb matches the commitment's verb, deliverable matches, recipient/sender aligns.
   - 0.65-0.84 : plausible fulfilment but missing or generic specifics.
   - 0.40-0.64 : weak signal — keyword overlap only, or fulfilment is implied but not direct.
   - <0.40 : not fulfilment.

2. COVERAGE (Ch2 only — for Ch3 always return "none" since coverage isn't meaningful for inbound):
   - "full"    : every deliverable named in the commitment is addressed in this single email
   - "partial" : at least one deliverable is addressed, others are not
   - "none"    : email does not address the commitment's deliverable

3. REASONING — 1-3 sentence trace explaining the match. Quote the relevant phrase from the email if helpful. The user reads this in the confirm prompt, so write it for them, not for an engineer.

ADVERSARIAL CASES — distinguish carefully:

A) SYMBOLIC COMPLIANCE (must NOT be high confidence):
   Commitment: "Send the Q3 quote by Friday"
   Outbound: "Hey, working on the Q3 quote, will send tomorrow!"
   → match_confidence ~0.20, coverage "none". This is acknowledgment, not fulfilment.

B) WRONG DELIVERABLE (low confidence, coverage none):
   Commitment: "Send the revised Q3 quote"
   Outbound: "Here's the Q2 quote you asked about earlier."
   → match_confidence ~0.30, coverage "none". Same shape, different deliverable.

C) PARTIAL DELIVERY (medium-high confidence, coverage partial):
   Commitment: "Send the Q3 quote AND schedule the demo"
   Outbound: "Here's the Q3 quote, attached. Will follow up on demo scheduling separately."
   → match_confidence ~0.75, coverage "partial". Quote delivered, demo unscheduled.

D) FULL DELIVERY (high confidence, coverage full):
   Commitment: "Send the revised Q3 quote by Friday"
   Outbound: "Attached is the revised Q3 quote for your review. Let me know if anything needs adjusting."
   → match_confidence ~0.92, coverage "full".

E) INBOUND IMPLICIT — POSITIVE SIGNAL (high confidence, coverage none since Ch3):
   Commitment: "Send the spec to Priya"
   Inbound from Priya: "Got the spec, thanks! Reviewing now."
   → match_confidence ~0.90, coverage "none". Counterparty acknowledged receipt.

F) INBOUND POLITE NUDGE (low confidence):
   Commitment: "Send the spec to Priya"
   Inbound from Priya: "Just checking — when can I expect the spec?"
   → match_confidence ~0.05. Counterparty is asking, not acknowledging.

G) VAGUE COMMITMENT (be more permissive):
   Commitment: "I'll get back to you" (is_vague: true)
   Outbound: "Hey, here are my thoughts on this — [follows with substantive reply]"
   → match_confidence ~0.80, coverage "full". For vague commitments, any substantive reply counts.

H) OFF-TOPIC EMAIL (not fulfilment):
   Commitment: "Send the Q3 quote"
   Outbound to same recipient: "Quick question — what time on Thursday?"
   → match_confidence ~0.10, coverage "none". Same person, different topic.

RESPOND WITH ONLY A JSON OBJECT:
{{
  "match_confidence": 0.85,
  "coverage": "full",
  "reasoning": "Email body contains the Q3 quote as attachment and matches the commitment's deliverable verbatim."
}}

CRITICAL: Return ONLY valid JSON. No markdown code blocks, no extra prose.
"""
