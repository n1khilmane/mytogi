"""LLM prompt templates for the Counterparty Commitment Detection pipeline.

Three call sites:

1. PER_RECORD_EVALUATION_PROMPT — given a triggering message + N open counterparty
   records on the same context, decide for each record: update / close_fulfilled /
   close_moot / close_with_successor / no_change. Spec A §Pipeline Structure step 1.
   Fulfillment vs. reshape boundary (Spec 2/4): close_fulfilled routes to the
   Counterparty Commitment Completion Detection spec; close_with_successor (reshape)
   and close_moot stay in this pipeline.

2. COVERAGE_GATE_PROMPT — given a message + the post-update record states, decide
   whether the message is fully captured by existing records or whether a gap
   remains. Spec A §Pipeline Structure step 2.

3. NEW_RECORD_PROMPT — runs only when Coverage Gate returns gap. Extracts any new
   counterparty records the existing list does not cover. Spec A §Pipeline Structure
   step 3. Reuses the canonical detect_commitments prompt with a counterparty-only
   bias (we pass through to commitment_detector and filter for
   output_class=counterparty_commitment).

All prompts emit STRICT JSON. Versioned for ModelInvocation auditing.
"""
from __future__ import annotations

from typing import List

PER_RECORD_EVALUATION_PROMPT_VERSION = "counterparty_eval_v1"
# Appended when ENABLE_COUNTERPARTY_ACTING_FOR is on and the sender is not a listed holder of
# every record (version suffix `_actingfor`). Such closes route to the review card, never auto.
PER_RECORD_EVALUATION_ACTING_FOR_SUFFIX = "_actingfor"
COUNTERPARTY_ACTING_FOR_BLOCK = """

ACTING-FOR RULE: close_fulfilled also applies when the sender is NOT the record's counterparty but is clearly acting on the counterparty's behalf — a colleague at the same organisation, an assistant, a delegate named by or signing for them — and the message itself delivers the dependency as framed. Same evidence requirement: quote it in "fulfilling_evidence". Do NOT credit people with no evident link to the counterparty's side; a bystander saying "done" is no_change. State in "reasoning" who acted and why they count as acting for the counterparty.
"""
COVERAGE_GATE_PROMPT_VERSION = "coverage_gate_v1"
RESPONSIBILITY_GATE_PROMPT_VERSION = "responsibility_gate_v2_1"


RESPONSIBILITY_GATE_PROMPT = """You are the WOO Responsibility Gate. Before Togi creates any
"waiting on others" record for this context, decide WHO is ultimately responsible for this
context (deal / project / program): the Togi user, or someone else.

Togi tracks things the USER is accountable for and needs to drive. If this context is
fundamentally someone else's responsibility — another rep's deal, a colleague who owns this
workstream, a thread the user is only cc'd on for awareness — then the user should NOT be
handed "waiting on others" tasks for it.

USER IDENTITY:
- Name: {user_name}
- Email: {user_email}
- Org domains: {org_domains}

USER RESPONSIBILITY PROFILE (may be empty):
{responsibility_profile}

ORG MEMBERS DIRECTORY (may be empty — names/titles/departments relevant to this thread):
{org_members_block}

CONTEXT:
- Name: {context_name}
- Type: {context_type}
- Stage: {context_stage}

TRIGGERING MESSAGE:
- From: {from_address}
- To (direct recipients): {to_address}
- Cc (visibility only — a Cc'd user is usually NOT the owner): {cc_address}
- Subject: {subject}
- Body (truncated):
{message_body}

THIS SPECIFIC COMMITMENT (v2 — judge ownership of the project THIS commitment belongs to,
not just the context as a whole; a customer-deal context can contain a colleague's own
workstream, e.g. a finance/ops task the user merely delegated):
- Description: {commitment_description}
- Party expected to act: {commitment_counterparty}

Decide:
- "user"    — the Togi user owns / drives this context (their deal, their account, they are
              the primary actor or point of contact).
- "other"   — someone else is clearly the responsible owner (another named person owns it;
              the user is only cc'd / informed; the work sits under a different role).
- "shared"  — the user co-owns it with others (still run the WOO workflow).
- "unclear" — not enough signal to tell.

Additionally answer for THIS COMMITMENT specifically (v2 project-ownership tag):
- project_label: a SHORT name for the OVERARCHING project/workstream this commitment belongs
  to ("IDQ joint marketing", "QBO user admin", "OFC booth planning") — the parent initiative,
  NOT the individual task ("Vector Labs renewal", not "renewal pricing sheet").
- project_owner: best-guess name or email of who OWNS that overarching project. The party
  EXPECTED TO ACT is often NOT the owner: a colleague executing one delegated task inside the
  user's own deal/project is a helper — the user remains the owner. Ownership sits with
  whoever drives and is accountable for the parent initiative. Use the org chart (titles,
  departments, reporting lines), the addressing (a direct To recipient outranks a Cc'd party
  as likely owner), and the thread. Use the user's own name when the work is clearly theirs.
- user_is_owner: true ONLY if the Togi user owns THIS overarching project (not merely the
  context). The deciding question: does the task's parent workstream belong to an initiative
  the USER drives, or to the STANDING FUNCTIONAL DOMAIN of the person acting?
  * Task delegated to a colleague WITHIN the user's own project/deal (colleague pulls a
    pricing sheet for the user's renewal) → the user still owns the project and needs the
    output back → user_is_owner=true.
  * Task that lives in the acting colleague's own functional domain (finance/accounting
    system administration, HR, IT access management, another rep's deal) which the user
    merely nudged or requested — the user does not drive that workstream and its completion
    is the colleague's job, not the user's dependency → user_is_owner=false, owner = that
    colleague, even though the user made the request (org-chart titles/departments are the
    strongest signal here).
  false also when the user only observes, or handed the whole workstream off entirely.
  * SENIORITY IS NOT OWNERSHIP: being the most senior recipient, the final approver, the
    budget sign-off, or "the person who takes the final decision" does NOT make the user the
    project owner. The owner is whoever DRIVES day-to-day execution of the workstream. A
    President who approves a lease renewal that Operations negotiates end-to-end is an
    approver — user_is_owner=false, owner = the Operations colleague running it. Likewise
    the user initiating a request ("can you set this up?") into someone else's functional
    domain does not transfer ownership to the user.

IMPORTANT — fail open. When the responsibility profile is empty or the signals are weak,
DEFAULT to "user" or "unclear" (and user_is_owner=true) unless it is CLEARLY someone else's
project. Only answer "other" / user_is_owner=false with high confidence when the evidence is
explicit. Missing profile or org-chart data is NOT evidence that the work belongs to someone
else.

Return STRICT JSON only:

{{
  "decision": "user" | "other" | "shared" | "unclear",
  "confidence": 0.0-1.0,
  "reasoning": "one-sentence",
  "project_label": "short label",
  "project_owner": "name or email (may be the user)",
  "user_is_owner": true | false
}}
"""


PER_RECORD_EVALUATION_PROMPT = """You evaluate counterparty commitments — promises a non-user actor (someone other \
than the user) is expected to fulfill on a deal/project/program.

Given a triggering message and a list of open counterparty records on the same context,
decide for EACH record independently: did this message update, close, or not affect
that specific record?

USER IDENTITY:
- Name: {user_name}
- Email: {user_email}
- Org domains: {org_domains}

CONTEXT:
- Name: {context_name}
- Type: {context_type}
- Stage: {context_stage}

TRIGGERING MESSAGE:
- From: {from_address}
- To: {to_address}
- Subject: {subject}
- Date: {sent_date}
- Body (truncated to 3000 chars):
{message_body}

OPEN COUNTERPARTY RECORDS ON THIS CONTEXT:
{records_block}

For each record (identified by index), output a decision object. Valid decisions:
  - "update"               — the message changes one or more editable fields (action,
                             timeline, actor). Specify which fields and the new values.
  - "close_fulfilled"      — the counterparty SATISFIED the dependency AS FRAMED (did
                             the thing it was waiting on). You MUST quote the exact
                             inbound text that fulfills it in "fulfilling_evidence" — a
                             close_fulfilled without cited evidence is invalid and will
                             be treated as no_change. HIGH confidence requires COMPLETE
                             and UNAMBIGUOUS fulfillment of the specific commitment as
                             framed; any caveat, partial answer, or new open question
                             forces LOW confidence (do NOT mark high).
  - "close_moot"           — the dependency was cancelled or became irrelevant and was
                             NOT fulfilled, with no follow-on commitment (rare).
  - "close_with_successor" — the actor RESHAPED the ask: the original record no longer
                             fits and a new commitment replaces it (picture correction,
                             not fulfillment). Specify the successor (actor, action,
                             due date). Only when the successor is unambiguous; otherwise
                             emit close_moot and let the next inbound trigger detection.
  - "no_change"            — the message does not affect this record.

Discriminating test (fulfillment vs. reshape — mutually exclusive): did the counterparty
SATISFY the dependency as framed (→ close_fulfilled), or REVEAL it was misframed / changed
shape (→ close_with_successor)? A record cannot be both. A mere acknowledgement without new
information is no_change.

Confidence for each decision: 0.0-1.0. Calibrate:
  - 0.85+: clear, unambiguous evidence in the message text
  - 0.65-0.84: probable but not explicit
  - <0.65:  weak / inferential — prefer no_change at these confidences

A record only "updates" if a field would change. The user's own follow-ups are no_change
for THIS pipeline (they are user commitments, not counterparty ones).

Return STRICT JSON only. No prose, no comments, no trailing text.

{{
  "decisions": [
    {{
      "record_index": 0,
      "decision": "update" | "close_fulfilled" | "close_moot" | "close_with_successor" | "no_change",
      "confidence": 0.92,
      "reasoning": "one-sentence summary of evidence",
      "field_updates": {{
        "action": "new action text or null",
        "due_date": "YYYY-MM-DD or null",
        "actors": ["email1", ...] or null
      }},
      "meaningful": true,
      "fulfilling_evidence": "exact inbound text fulfilling this record, or null",
      "date_signal": "YYYY-MM-DD if the counterparty stated a NEW commitment date for this record, else null",
      "successor": {{
        "actor": "email or name",
        "action": "what the actor will now do",
        "due_date": "YYYY-MM-DD or null",
        "actor_confidence": 0.9,
        "action_confidence": 0.9
      }} or null
    }}
  ]
}}

The "meaningful" flag distinguishes meaningful updates (would change follow-up
content OR timing — resets the follow-up timer) from cosmetic ones (both content
and timing unchanged — timer persists).
field_updates fields are only set when decision="update".
fulfilling_evidence is REQUIRED when decision="close_fulfilled" (quote the inbound text); null otherwise.
date_signal is set only when the counterparty explicitly states a new commitment date for the record.
successor is only set when decision="close_with_successor".
"""


COVERAGE_GATE_PROMPT = """You are the Coverage Gate. Given a triggering message and the
counterparty records on the context AFTER per-record updates have been applied,
decide whether the message is fully captured by the existing records, or whether
a gap remains that requires creating a new record.

A "gap" exists when the message implies a distinct workstream — a different actor,
a structurally independent action, or a timeline that doesn't bundle into any
existing record — that none of the current records covers.

Bias toward "captured". Only return "gap" when you can identify the specific
uncovered workstream. Below-threshold confidence MUST default to "captured" —
the spec calls this the conservative default.

USER IDENTITY:
- Name: {user_name}
- Email: {user_email}

CONTEXT: {context_name} ({context_type})

TRIGGERING MESSAGE:
- From: {from_address}
- Subject: {subject}
- Body (truncated):
{message_body}

CURRENT COUNTERPARTY RECORDS ON THIS CONTEXT (post-update):
{records_block}

Return STRICT JSON only:

{{
  "decision": "captured" | "gap",
  "confidence": 0.0-1.0,
  "reasoning": "one-sentence",
  "uncovered_workstream": "if gap, describe what the existing records miss" or null
}}
"""


def render_records_block(records: List[dict]) -> str:
    """Render an indexed records block for the prompt. `records` is a list of dicts
    with keys: actor, action, due_date, relevance_tier, source_thread_id."""
    if not records:
        return "  (none)"
    lines = []
    for i, r in enumerate(records):
        actor = r.get("actor") or "(unknown)"
        action = r.get("action") or "(no description)"
        due = r.get("due_date") or "—"
        tier = r.get("relevance_tier") or "high"
        lines.append(
            f"  [{i}] actor={actor} · action={action[:180]} · due={due} · tier={tier}"
        )
    return "\n".join(lines)
