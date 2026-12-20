"""Commitment Detector — Three-Gate Test via Gemini LLM.

All three gates must pass for a commitment to be detected:
  Gate 1: Action — does content specify/imply something needs to happen?
  Gate 2: Actor — can a responsible party be identified?
  Gate 3: Temporal — is there an explicit or implied timeline?

Anti-commitment override applied after all three gates pass.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import structlog

from app.config import settings
from app.models import CommitmentDirection, CommitmentExplicitness, CommitmentType, OutputClass
from app.services.ai.gemini import _generate, _repair_json
from app.services.ai.invocation_capture import CaptureContext, write_invocation_row
from app.services.detection.commitment_detector_prompts import (
    COMMITMENT_DETECTION_PROMPT,
    COMMITMENT_DETECTION_PROMPT_VERSION,
    OWNERSHIP_TAG_PROMPT_VERSION,
)

logger = structlog.get_logger()


# v2.2: maps the 9 commitment types into 4 routing classes (spec §2.1).
# The classifier is told the mapping explicitly in the prompt; this constant
# is the authoritative server-side fallback used by _validate_commitment when
# the LLM omits or invents output_class.
TYPE_TO_OUTPUT_CLASS: Dict[str, str] = {
    "standard": OutputClass.user_commitment.value,
    "response": OutputClass.user_commitment.value,
    "meeting_prep": OutputClass.user_commitment.value,
    "received": OutputClass.counterparty_commitment.value,
    "dependency": OutputClass.counterparty_commitment.value,
    "follow_up_pending": OutputClass.counterparty_commitment.value,
    "closure_event": OutputClass.context_event.value,
    "conditional": OutputClass.deferred_intent.value,
    # constraint is special — never produces a standalone commitment; attaches
    # as metadata on its referenced atomic (spec §2.1). Routed via post_processor.
    "constraint": OutputClass.context_event.value,
}


@dataclass
class DetectedCommitment:
    """A single commitment detected from source content."""
    type: str  # CommitmentType value
    direction: str  # "made" or "received"
    explicit_or_implicit: str  # "explicit" or "implicit"
    description: str  # One-line human-readable summary
    source_text: str  # Relevant excerpt from source
    title: str = ""  # Verb-first headline (≤80 chars), distinct from description
    estimated_minutes: Optional[int] = None  # 1-60 effort estimate; falls back to 15
    flags: List[str] = field(default_factory=list)
    confidence: Dict[str, str] = field(default_factory=dict)  # {action, actor, temporal, composite}
    # v2.2 Composition Layer fields. Defaults preserve v2.1 callers that don't
    # set them — the v2.2 path always sets them explicitly.
    output_class: str = OutputClass.user_commitment.value
    counterparty_name: Optional[str] = None
    counterparty_email_or_domain: Optional[str] = None
    # context_label: account name (external counterparty) or deal/project/program name
    # (internal counterparty). Used by Composition Layer R3.
    context_label: Optional[str] = None
    # For constraint atomics: 0-based index into this same response's commitments
    # array pointing at the atomic this constraint attaches to. null = orphan.
    relates_to_atomic_index: Optional[int] = None
    # Stable position in the LLM response (filled in by parser). Needed so
    # constraint.relates_to_atomic_index can be resolved after validation drops
    # invalid atomics from the list.
    atomic_index: Optional[int] = None
    # v2.2 R4 — ISO 8601 date the LLM derived from explicit deadline language.
    # None when no explicit deadline. Used by Composition Layer for the 7-day
    # temporal-coherence check (spec §3.1 R4 and §3.4 deadline inheritance).
    action_deadline_iso: Optional[str] = None
    # v2.4 Completion Detection: true when the commitment language lacks a
    # specific deliverable, timeline, or measurable output ("I'll get back to
    # you", "we'll discuss"). Lowers the Ch2/Ch3 auto-close thresholds at
    # completion time (spec §Edge Cases / Implicit fulfillment).
    is_vague: bool = False
    # WOO Responsibility Gate (Gate B) — only meaningful on counterparty atomics.
    # True when the counterparty action yields a deliverable/outcome OWED TO the user
    # or BLOCKING the user's work; False when it's handled internally / FYI with nothing
    # coming back to the user. None = the model didn't answer → treated as True (fail-open,
    # so flag-off / legacy behavior is unchanged). Filtered in the counterparty evaluator.
    user_dependency: Optional[bool] = None
    # One-line generated rationale for the card ("what's needed / why it matters / why now").
    # v2.8: requested on EVERY pass (user + counterparty), never a quote from the source.
    # Persisted to Commitment.detectionReasoning.
    why: Optional[str] = None
    # Detection v2.9 — Ownership Tag (ENABLE_DETECTION_OWNERSHIP_TAG). Answered on every
    # atomic; None on any field = the model didn't answer / flag off → fail-open (no cache
    # seed, Gate C falls back to its own LLM call). Consumed by
    # counterparty_evaluator.assess_atomic_ownership and the inbound post-processor seed;
    # never changes emission.
    project_label: Optional[str] = None
    project_owner: Optional[str] = None
    user_is_owner: Optional[bool] = None
    ownership_confidence: Optional[float] = None
    # Filled by assess_atomic_ownership with the verdict that actually decided this atomic
    # (tag, reused same-project slot, standalone Gate C, or a user override); persisted
    # as Commitment.ownership. Never emitted by the model.
    ownership_reasoning: Optional[str] = None
    ownership_source: Optional[str] = None


def _sanity_check_counterparty_atomics(
    commitments: List["DetectedCommitment"],
    from_address: str,
    recipient_emails: Optional[List[str]],
    org_domains: List[str],
    channel: str = "inbound",
) -> None:
    """Defense-in-depth behind the v2.6 prompt rules (third-party hop, direction
    inversion). Never hard-drops: demotes actor confidence to "low" so the existing
    medium+ thresholds in the counterparty pipeline filter the atomic downstream,
    and flags it for eval visibility. Fail-open when recipients weren't supplied."""
    if recipient_emails is None:
        return
    sender = _bare_email(from_address)
    thread_parties = {sender} | {_bare_email(r) for r in recipient_emails}
    thread_parties.discard("")
    org_set = {d.lower().strip() for d in org_domains if d}
    sender_domain = sender.rsplit("@", 1)[-1] if "@" in sender else ""
    for c in commitments:
        if c.output_class != OutputClass.counterparty_commitment.value:
            continue
        cp = (c.counterparty_email_or_domain or "").strip().lower()
        if not cp or cp == "__internal__":
            continue
        # Third-party hop: a WOO's counterparty must actually be on this message
        # (sender or recipient) — a party only NAMED in the body was never engaged.
        # EXCEPT type="dependency": the prompt explicitly instructs emitting those
        # for named-but-not-addressed parties ("Legal will get back to you",
        # "our security team will return the questionnaire") — flag only.
        if "@" in cp and cp not in thread_parties:
            c.flags.append("counterparty_not_in_thread")
            if c.type != "dependency":
                c.confidence["actor"] = "low"
            continue
        # Direction inversion: an internal sender promising something to an external
        # party means the external party is being SERVED, not owing — never a WOO.
        # Inbound only: on the user's own OUTBOUND message, asking an external
        # recipient for something IS the core WOO case (direction is the prompt's
        # RULE E job there, not a domain check's).
        if channel == "outbound":
            continue
        cp_domain = cp.rsplit("@", 1)[-1] if "@" in cp else cp
        if sender_domain in org_set and cp_domain and cp_domain not in org_set:
            c.confidence["actor"] = "low"
            c.flags.append("direction_inversion_suspect")


def _bare_email(addr: str) -> str:
    """'Name <a@b.com>' / 'a@b.com' → 'a@b.com' lowercase; '' when unparseable."""
    addr = (addr or "").strip().lower()
    if "<" in addr and ">" in addr:
        addr = addr.split("<", 1)[1].split(">", 1)[0].strip()
    return addr if "@" in addr else ""


@dataclass
class CommitmentDetectionResult:
    """Result from the commitment detector."""
    commitments: List[DetectedCommitment]
    raw_response: Optional[str] = None
    # ID of the model_invocations row written for this detection call (when capture
    # is enabled). Callers use this to back-patch the emailProcessedId/meetingProcessedId
    # FK after the corresponding processed-row is created.
    invocation_id: Optional[UUID] = None


GATE2_SUPPRESSION_BLOCK = """
GATE 2 INBOUND SUPPRESSION (v2.2 — applied when source is inbound counterparty mail):
If channel is "inbound" AND Gate 2 resolves to the SENDER as the actor (the sender is self-committing to do something), DO NOT EMIT this atomic. Counterparty commitments belong on a separate "Waiting on Others" surface that we will populate post-fulfillment in a later release.
This suppression does NOT apply when channel is "outbound" (Kit acting on the user's behalf) — emit normally.
Gate 2 itself is unchanged; only the emission step is suppressed.
"""

# v2.4 (item 8a) — suppress outbound questions/requests directed at the recipient
# being mis-detected as the user's own task. Gated by ENABLE_OUTBOUND_QUESTION_SUPPRESSION
# (default off) so it ships dark and is enabled only AFTER the labeled eval passes
# (backend/tests/outbound_question_eval.json). Appended to the normal-pass Gate 2 block.
OUTBOUND_QUESTION_SUPPRESSION_BLOCK = """

OUTBOUND QUESTION SUPPRESSION (v2.4 — applied when channel is "outbound"):
When the user is ASKING the recipient to do something — a question or request whose actor is the RECIPIENT, not the user (e.g. "Can you send the project timeline?", "Could you confirm the budget?", "When will you have the redlines?", "Please share the spec", "Let me know your availability") — this is NOT a user_commitment. The user has not committed to do anything; they are waiting on the other party, so emitting a self-task here is a false positive. DO NOT emit a user_commitment for it.
Distinguish by the resolved actor of the action:
- actor = the user ("I will / I'll / we'll …", "let me send/get/draft …") → emit user_commitment normally.
- actor = the recipient ("can you / could you / would you / please <verb> / when will you …") → do NOT emit a user_commitment.
A genuine self-commitment in the SAME message ("I'll send the quote by Friday") is still emitted normally — only the recipient-directed ask is suppressed.
"""

# Outbound Delegation mode (Spec 2 extension — "Waiting on Others" derived from the
# user's OWN sent message). The Channel-2 sent scan runs detection in THIS mode so the
# detector EMITS what the user has just delegated/requested of others.
OUTBOUND_DELEGATION_EMIT_BLOCK = """
OUTBOUND DELEGATION MODE (this pass reads the USER'S OWN sent message and detects what the user is now WAITING ON others to do):
The user is the SENDER of this message. Detect work the user delegates, assigns, or requests from a recipient or a named third party, and EMIT it as a counterparty commitment (something the user now waits on the other party for). EMIT:
- The user asks/requests the recipient to do something: "Can you review the spec?", "Please send the redlines by Friday", "@Sales & Marketing, please review the latest update", "let me know your availability".
- The user asks the recipient a SPECIFIC QUESTION whose answer they now await — requesting a timeline, date, estimate, decision, number, status, or a named piece of information the recipient owes back: "What's a reasonable timeline for clarifying the action plan and estimated timelines?", "When can you have the redlines?", "What's your estimate for the rollout?", "Which vendor did we land on?", "Can you confirm the final budget figure?". A bare WH-question ("what / when / which / how much / who") that asks the recipient for a concrete answer IS a delegated ask — the recipient (or the named party asked) is the actor who owes the reply. Emit ONE atomic waiting on that answer.
- The user delegates / loops in a party to act: "Looping in Sales & Marketing to expedite the process", "I've asked the security team to complete the questionnaire", "handing this to Legal".
- The user defers an answer/action to a third party: "contact Christof directly for any questions", "Legal will get back to you on the MSA", "Christof will share the revised pricing".
For each, emit ONE atomic with: output_class = "counterparty_commitment", type = "dependency" (a named third party) or "received" (the direct recipient), direction = "received", and counterparty_name / counterparty_email_or_domain = the party the user is now waiting on. For an internal team with no specific external email (e.g. "Sales & Marketing", "Legal"), set counterparty_name to the team name and counterparty_email_or_domain = "__internal__".
DO NOT emit:
- The user's OWN commitments ("I'll send the quote Friday", "I'll review it tonight") — a different pass owns those; here emit ONLY what OTHERS now owe.
- Pure acknowledgements / FYI / status with no action owed by anyone ("Thanks for sharing", "Sounds good", "Great work").
- Things the user states are already done with nothing left pending.
- CONDITIONAL PROPOSALS (v2.6): the user merely FLOATS a possible future step gated on an uncertain outcome — "Assuming the budget clears, maybe we could pilot it", "wouldn't the best approach be to contact Dan?". Nobody has been asked to do anything concrete yet and nobody has committed; the named party (even "us both") owes nothing. This holds EVEN WHEN the floated step names concrete activities (brainstorm, meet, set a date/time, align). Emit type = "conditional" with output_class = "deferred_intent" if a proposed step is specific enough to watch for, otherwise emit NOTHING. NEVER emit counterparty_commitment for this shape.
  WORKED EXAMPLE (follow it exactly): the sent message ends "WDYT? How can this be improved? If everything checks out, I think the best next step would be for us both to brainstorm possible content ideas and set a date/time to meet and align."
  CORRECT output: exactly ONE counterparty atomic — "Provide feedback on the proposed plan" (the recipient owes their thoughts). The brainstorming and the meeting are steps of a plan that is still being critiqued and gated on "if everything checks out": emit them as type="conditional"/deferred_intent or not at all.
  WRONG output (do NOT produce): counterparty atomics like "Brainstorm content ideas" or "Set date/time to meet and align" — those turn a tentative proposal into fake obligations.
- A third party the user merely SUGGESTS the recipient contact ("I'd suggest emailing Dan directly", "either of you could contact Dan") — that third party has not been engaged and owes nothing; if the recipient is now OBLIGED to do the outreach, the counterparty is the recipient, never the suggested third party.
- COURTESY / CLOSING lines that merely invite an OPTIONAL response — these are politeness, NOT a delegated task the user is waiting on. Emit NOTHING for: "let me know if anything needs changing", "let me know if you have any questions", "let me know your thoughts", "let me know if that works", "feel free to reach out", "happy to help", "reach out if you need anything", "let me know if I can help". A real delegation HANDS OFF a concrete deliverable the user actively awaits ("looping in Irina to own the backup role", "I've asked Legal to review the DPA by Thursday", "can you send the redlines by Friday"). DISTINGUISH from the QUESTION case above: a question that requests a SPECIFIC answer the recipient owes — a timeline, date, decision, number, status, or named info ("what's the timeline?", "when can you send X?", "which option did you pick?") — IS a real ask and MUST be emitted; only VAGUE, open invitations for optional opinion or availability ("let me know your thoughts", "any questions?", "does that work?") are courtesy and emit NOTHING.
GRANULARITY: emit ONE atomic per distinct hand-off. Do NOT split a single delegation into multiple atomics, and do NOT emit both a verbose and a terse version of the same ask.
Gate 1 (a concrete action is owed — this INCLUDES the recipient owing a substantive ANSWER to a specific question, e.g. a timeline, estimate, or decision, not only a document or task) and Gate 2 (a SPECIFIC actor — the recipient or a named party — can be identified) must both pass. If no identifiable party owes a concrete deliverable or answer, emit NOTHING.
For EACH atomic also set `why`: a single concise sentence explaining WHY the user is waiting on this — who the user delegated/handed this to and what they now owe back (e.g. "Legal is reviewing the DPA and owes redlines before the user can send it"). Plain, specific, no preamble.
FINAL CHECK — apply to EVERY counterparty atomic before you output it. Re-read the exact sentence it came from. If that sentence (a) is gated by conditional or hedged framing ("if...", "assuming...", "maybe", "we could...", "I think the next step would be...", "it'd be best to...", "it's probably best to..."), or (b) is a step in a plan the sender is asking the recipient to critique ("WDYT?", "How can this be improved?", "thoughts?"), it is a PROPOSAL, not a hand-off — the atomic must NOT be counterparty_commitment. Re-emit it as type = "conditional" (output_class "deferred_intent") or drop it. A message that lays out a tentative plan and asks for feedback yields AT MOST ONE counterparty atomic: the feedback the recipient owes.
"""

# Counterparty-detection mode (Spec 2 — Pending Blockers "Waiting on Others"). The
# counterparty pipeline's new-record evaluation runs detection in THIS mode instead of the
# inbound suppression above, so the detector EMITS what the other side owes the user.
COUNTERPARTY_EMIT_BLOCK = """
COUNTERPARTY DETECTION MODE (this pass detects what the OTHER side owes the USER):
Your PRIMARY task this pass is to emit COUNTERPARTY commitments — things the sender, or a
third party named in the message, has committed to deliver TO the user and the user is now
waiting on. EMIT these (do NOT suppress them):
- Sender self-committing to the user ("I'll send you the signed MSA by Friday", "I'll get
  you the revised pricing by Thursday", "we'll have the redlines back to you Wednesday").
- A named third party committing on the user's deal ("our security team will return the
  questionnaire next Tuesday").
Do NOT emit (RULE E applies in this mode too): a sender from the USER'S OWN org promising a
deliverable to an EXTERNAL recipient ("please wait and {user} or I will get back to you with
a proposition") — the deliverable is owed to the external party, not to the user; the user is
a co-actor or observer there, not waiting on anyone. Emit nothing for that promise (the
user's own part, if any, belongs to the user_commitment pass).
For each, emit ONE atomic with: output_class = "counterparty_commitment", type = "received"
(or "dependency" for a third party), direction = "received", and counterparty_name /
counterparty_email_or_domain = the party who OWES the deliverable (the sender or named third
party — NOT the user). Set confidence.actor / confidence.action = "high" when the actor and
the deliverable are explicit. Do NOT emit a user_commitment for the sender's own promise.
If the message ALSO contains a genuine ask of the user, emit that separately as a
user_commitment per the normal rules.
GRANULARITY: emit exactly ONE atomic per distinct promise/deliverable. A single promise
("Once I have it, I'll get you the budget approval by Friday") is ONE atomic — do NOT split
it into multiple (e.g. NOT both "get budget approval" and "send approval by Friday"). Fold
the condition, timing, and deliverable of one promise into that single atomic's description.
For EACH atomic also set `why`: a single concise sentence explaining WHY the user is waiting
on this — who owes what and why it matters to the user's deal/work (e.g. "Dana owes the
countersigned MSA before the deal can close"). Plain, specific, no preamble.
"""

# Optional, stricter consolidation appended to the counterparty emit block when
# settings.ENABLE_COUNTERPARTY_CONSOLIDATION is on. Targets the case where one party owes
# several sub-answers that are really ONE reply to one thread (they were being split into
# 3–5 near-duplicate WOO cards). Ships dark; enable only after the labeled eval passes.
COUNTERPARTY_CONSOLIDATION_BLOCK = """
CONSOLIDATION (waiting-on): When the SAME party owes the user MULTIPLE answers,
confirmations, or sub-responses that together form ONE reply to ONE question or thread,
emit ONE atomic capturing the whole response — do NOT split each sub-point into its own
atomic. Example: a counterparty who needs to "reply with the number of analog outputs",
"confirm whether daisy-chaining reaches it", and "consider a trial" — all in reply to one
email — owes ONE thing: a response on that topic. Emit a single atomic (e.g. "Reply to
the user about the analog-output / daisy-chaining question"), NOT three-to-five. Keep
promises separate ONLY when they are genuinely distinct deliverables — different artifacts,
recipients, or timelines — mirroring the KEEP-SEPARATE rule.
"""

# WOO Responsibility Gate — Gate B (dependency test). Appended to the counterparty emit
# blocks (inbound + outbound delegation) when ENABLE_WOO_RESPONSIBILITY_GATE is on. The
# counterparty pipeline reads `user_dependency` and DROPS (to a hidden, recoverable state)
# any WOO the user isn't actually waiting on. Same injection pattern as
# COUNTERPARTY_CONSOLIDATION_BLOCK / OUTBOUND_QUESTION_SUPPRESSION_BLOCK.
WOO_DEPENDENCY_GATE_BLOCK = """
USER-DEPENDENCY TEST (set `user_dependency` on every counterparty atomic you emit):
A "waiting on others" record is only useful if the USER is actually waiting on it. For each
counterparty atomic, decide whether the counterparty's action produces a deliverable or
outcome that is OWED TO the user, or that BLOCKS the user's own work.
- user_dependency = true: the counterparty will deliver something back to the user, answer
  the user, unblock the user, or hand the user an artifact/decision the user needs
  ("I'll send you the signed MSA", "we'll get you the revised pricing", "our security team
  will return the questionnaire to you", "Legal will get back to you on the redlines").
- user_dependency = false: the counterparty is merely describing INTERNAL activity on their
  own side, coordinating among their own people, or sharing status/FYI, with NOTHING coming
  back to the user and nothing the user is blocked on ("we'll handle it internally with our
  team", "I'll sync with my colleagues", "we're discussing it on our end", "our team is
  looking into it"). These are NOT things the user waits on — set false.
Include a one-line `user_dependency_reason`. When unsure, prefer true (do not suppress on a
guess). Emit the atomic either way with the flag set; the pipeline decides what to hide.
"""

# Detection v2.9 — Ownership Tag. Appended in EVERY mode (plain inbound included) when
# ENABLE_DETECTION_OWNERSHIP_TAG is on. Pure routing metadata: the counterparty pipeline
# reads it in assess_atomic_ownership (label the WOO with project/owner; an inbound WOO on
# a project the user confidently does NOT own is hidden, recoverable) and the inbound
# post-processor seeds the per-counterparty ownership cache
# from USER commitments so a later outbound reply decides with the inbound context.
# Same injection pattern as WOO_DEPENDENCY_GATE_BLOCK. No {placeholders}: this text is
# concatenated into gate2_block BEFORE the outer .format() call.
OWNERSHIP_TAG_BLOCK = """
PROJECT OWNERSHIP TAG (answer on EVERY atomic you emit — user_commitment AND
counterparty_commitment alike). This NEVER changes whether you emit an atomic, its type,
or its output_class; it is routing metadata answered only for atomics that already passed
every gate and rule above. Add these four keys to every commitment object:
- "project_label": SHORT name of the OVERARCHING project / deal / workstream this atomic
  belongs to — the parent initiative, not the individual task.
- "project_owner": best-guess name or email of who OWNS and DRIVES that project day to day.
  The party who must ACT on this atomic is often NOT the owner: someone executing one
  delegated task inside another person's project is a helper, not the owner.
- "user_is_owner": true ONLY if the user owns and drives the OVERARCHING project (not just
  this atomic). Being asked to approve, sign off, give the go-ahead, or being the most
  senior recipient does NOT make the user the owner when someone else runs the project.
- "ownership_confidence": 0.0-1.0, your confidence in user_is_owner.
The deciding question: does this atomic's parent workstream belong to an initiative the
user DRIVES, or to the STANDING FUNCTIONAL DOMAIN of the other person (finance /
accounting systems, HR, IT access, legal, operations, another rep's deal)? A request the
user makes INTO someone else's domain does not transfer ownership to the user — that
colleague owns the work, the user only nudged it. Org-chart titles and departments are the
strongest signal. A colleague executing one delegated task INSIDE the user's own deal or
project is a helper — the user still owns it.
FAIL OPEN: weak or ambiguous signal → user_is_owner = true with LOW ownership_confidence.
Answer false only with ownership_confidence >= 0.75 on explicit evidence: a named other
owner, work that lives in another person's functional domain, or an org-chart title.
Example — the user asks the HR manager to switch the payroll provider settings: the
  counterparty_commitment emits as usual; tag it project_owner = the HR manager,
  user_is_owner false, ownership_confidence 0.85 (their functional domain).
Example — a colleague asks the user for sign-off on the COLLEAGUE'S own initiative:
  "Can you approve the purchase order so I can kick off the laptop refresh next week?"
  → the user_commitment "Approve the purchase order" still emits as usual; tag it
    project_label "laptop refresh", project_owner = the colleague, user_is_owner false,
    ownership_confidence 0.85.
Example — a customer asks the user, who owns the deal, to send updated contract terms:
  → user_commitment emits as usual; user_is_owner true, ownership_confidence 0.9.
"""

# v2.9 — the same four keys shown INSIDE the JSON example, inserted at render time after
# this exact line of the example. Without them the model follows the example shape and
# drops the keys on a share of plain-inbound responses. String insertion keeps the
# template (and the flag-off prompt) byte-identical; test_ownership_tag_block_only_when_flag_on
# guards the anchor. Values are neutral hints so they never prime an answer.
_OWNERSHIP_SCHEMA_ANCHOR = '      "is_vague": false,\n'
OWNERSHIP_SCHEMA_KEYS = (
    '      "project_label": "<parent project / deal / workstream this atomic belongs to>",\n'
    '      "project_owner": "<name or email of who drives that project; may be the user>",\n'
    '      "user_is_owner": true|false,\n'
    '      "ownership_confidence": 0.0-1.0,\n'
)
# Gate B — same trick for `user_dependency`. WOO_DEPENDENCY_GATE_BLOCK asks for it on every
# counterparty atomic, but with the keys absent from the JSON example the model dropped
# them on ~2/3 of outbound-delegation responses (prod Sep 15-22 2026: 36 of 111 carried
# the field) and the gate failed open. Inserted only when that block is in the prompt.
# The boolean ONLY: every wording tried for a `user_dependency_reason` hint here primed the
# model one way or the other (eval Sep 22 2026 — "what the counterparty owes back" flipped
# an ambiguous ownership tag to not-owner; "never changes whether an atomic is emitted"
# turned a "we'll handle it internally" note into two WOOs). Nothing reads the reason.
# Position matters too: the key is generated AFTER the ownership keys on purpose. Placed
# earlier (next to the counterparty keys) the model sets it before it has reasoned about
# who owns the project and Jordan's Global Entry approval came back user_dependency=true
# on 3 of 3 eval runs; after the ownership keys it was false on 9 of 9.
DEPENDENCY_SCHEMA_KEYS = '      "user_dependency": true|false,\n'


USER_IDENTITY_BLOCK_TEMPLATE = """
USER IDENTITY (v2.2 Gate 2 anchor — actor resolves to the user ONLY on a match here):
primary_email: {primary_email}
email_aliases: {email_aliases}
display_name: {display_name}
name_variations: {name_variations}
organization_domains: {organization_domains}
{org_members_block}
GATE 2 RESOLUTION RULES (v2.2):
- Direct address ("X, can you ...") → user-as-actor ONLY if X matches display_name or any name_variation (case-insensitive). If X is a different name, the user is NOT the actor — do NOT emit a user_commitment.
- Sole TO recipient → user-as-actor ONLY if the address matches primary_email or any email_alias. CC alone is NOT actor.
- Group address ("team", "everyone", "all") containing the user → user-as-actor WITH the group_context flag.
- No identity match → atomic NOT emitted (same suppression behavior as the sender-as-actor case).
{org_members_rules}"""


ORG_MEMBERS_RULES_BLOCK = """
GATE 2 ORG MEMBER DISAMBIGUATION (v2.3 — applied AFTER the four rules above):
- If the addressed name OR named actor matches an ORG MEMBERS DIRECTORY entry whose email is NOT primary_email and NOT any email_alias → the user is NOT the actor. Do NOT emit a user_commitment for that atomic. (You MAY emit it as a counterparty_commitment with that member as counterparty, subject to the existing inbound suppression.)
- First-name collision (e.g., two directory entries share a first name): if the source text contains a last-name or email that disambiguates to a non-user member → suppress user_commitment. If genuinely ambiguous between the user and a non-user member → emit with flags=["ownership_ambiguity"] and confidence.actor=low.
- An email from a DIRECTORY member to the user describing THEIR OWN task ("I'll send the proposal") → counterparty_commitment with the sender as counterparty, NEVER user_commitment.
- When the sender is the user's manager (managerEmail anywhere in the directory points to user) and they describe their own action — same rule: counterparty, not user.
"""


def _format_user_identity_block(
    identity: Optional[Dict[str, Any]],
    relevant_text: str = "",
) -> str:
    """Render the v2.2 User Identity prompt block, or empty if no identity supplied.
    When `org_members` is present AND the feature flag is on AND at least one
    member is mentioned in `relevant_text`, renders the v2.3 ORG MEMBERS DIRECTORY
    block + matching Gate 2 rules. The directory is scoped to thread-relevant
    members only (sender, recipients, named-in-body) to keep the prompt small."""
    if not identity:
        return ""
    def _join(items):
        if not items:
            return "(none)"
        return ", ".join(str(x) for x in items if x)

    org_members = identity.get("org_members") or []
    use_orgchart = (
        getattr(settings, "ENABLE_ORGCHART_GATE2", False)
        and bool(org_members)
    )

    org_members_block = ""
    org_members_rules = ""
    if use_orgchart:
        relevant_members = _filter_relevant_members(org_members, relevant_text)
        if relevant_members:
            org_members_block = _format_org_members_block(relevant_members)
            org_members_rules = ORG_MEMBERS_RULES_BLOCK

    return USER_IDENTITY_BLOCK_TEMPLATE.format(
        primary_email=identity.get("primary_email") or "(unknown)",
        email_aliases=_join(identity.get("email_aliases") or []),
        display_name=identity.get("display_name") or "(unknown)",
        name_variations=_join(identity.get("name_variations") or []),
        organization_domains=_join(identity.get("organization_domains") or []),
        org_members_block=org_members_block,
        org_members_rules=org_members_rules,
    )


# Hard ceiling. With thread-resolved filtering the practical case is <10 members;
# this cap only fires on freak emails that mention dozens of colleagues.
MAX_ORG_MEMBERS_IN_PROMPT = 50

# Name tokens shorter than this are too noisy to match as whole-word (e.g.,
# "Bo", "Li"). Email substring match still works for those.
_MIN_NAME_TOKEN_LEN = 3


def _filter_relevant_members(
    members: List[Dict[str, Any]],
    haystack: str,
) -> List[Dict[str, Any]]:
    """Keep only members whose email OR a name-token (≥3 chars, whole-word)
    appears in `haystack`. Email match wins outright; name match uses regex
    word boundaries so 'Mark' doesn't fire on 'marked'.

    Empty haystack → empty result (no relevant members). Caller should skip
    rendering the directory block in that case."""
    if not haystack or not members:
        return []
    text = haystack.lower()
    matched: List[Dict[str, Any]] = []
    for m in members:
        email = (m.get("email") or "").lower()
        if email and email in text:
            matched.append(m)
            continue
        name = (m.get("name") or "").strip()
        if not name:
            continue
        tokens = [t for t in re.split(r"[\s\-]+", name) if len(t) >= _MIN_NAME_TOKEN_LEN]
        if not tokens:
            continue
        # Build a single regex of \b(tok1|tok2|...)\b — single scan per member.
        pattern = re.compile(
            r"\b(" + "|".join(re.escape(t.lower()) for t in tokens) + r")\b"
        )
        if pattern.search(text):
            matched.append(m)
    if len(matched) > MAX_ORG_MEMBERS_IN_PROMPT:
        matched = matched[:MAX_ORG_MEMBERS_IN_PROMPT]
    return matched


def _format_org_members_block(members: List[Dict[str, Any]]) -> str:
    """Render the (already-filtered) directory as compact one-line-per-member."""
    if not members:
        return ""
    sorted_members = sorted(members, key=lambda m: (m.get("name") or "").lower())
    lines = []
    for m in sorted_members:
        name = m.get("name") or ""
        email = m.get("email") or ""
        title = m.get("title") or ""
        dept = m.get("dept") or ""
        bits = [name, email]
        if title:
            bits.append(title)
        if dept:
            bits.append(dept)
        lines.append("- " + " · ".join(bits))
    return (
        "\nORG MEMBERS DIRECTORY (people from the user's organisation referenced in this thread — these are NOT the user):\n"
        + "\n".join(lines)
        + "\n"
    )


def _compute_composite_confidence(conf: Dict[str, str]) -> str:
    """Compute composite confidence from per-gate values."""
    values = [conf.get("action", "medium"), conf.get("actor", "medium"), conf.get("temporal", "medium")]
    if all(v == "high" for v in values):
        return "high"
    if any(v == "low" for v in values):
        return "low"
    return "medium"


VALID_TYPES = {e.value for e in CommitmentType}
VALID_DIRECTIONS = {e.value for e in CommitmentDirection}
VALID_EXPLICITNESS = {e.value for e in CommitmentExplicitness}
VALID_FLAGS = {"ownership_ambiguity", "low_specificity", "group_context", "agent_context", "misdirected"}
VALID_CONFIDENCE = {"high", "medium", "low"}
VALID_OUTPUT_CLASSES = {e.value for e in OutputClass}


def _validate_commitment(raw: Dict[str, Any], atomic_index: Optional[int] = None) -> Optional[DetectedCommitment]:
    """Validate and normalize a single commitment from LLM output.

    atomic_index is the 0-based position in the LLM response, preserved on the
    DetectedCommitment so constraint atomics can reference siblings by index
    after the post-processor filters invalid entries.
    """
    # Required fields
    description = raw.get("description", "").strip()
    if not description:
        return None

    # Type
    ctype = raw.get("type", "standard")
    if ctype not in VALID_TYPES:
        ctype = "standard"

    # Direction
    direction = raw.get("direction", "made")
    if direction not in VALID_DIRECTIONS:
        direction = "made"

    # Explicitness
    eoi = raw.get("explicit_or_implicit", "explicit")
    if eoi not in VALID_EXPLICITNESS:
        eoi = "explicit"

    # Source text
    source_text = raw.get("source_text", "")

    # Flags — filter to valid values
    flags = [f for f in raw.get("flags", []) if isinstance(f, str) and f in VALID_FLAGS]

    # Confidence
    raw_conf = raw.get("confidence", {})
    if not isinstance(raw_conf, dict):
        raw_conf = {}
    confidence = {
        "action": raw_conf.get("action", "medium") if raw_conf.get("action") in VALID_CONFIDENCE else "medium",
        "actor": raw_conf.get("actor", "medium") if raw_conf.get("actor") in VALID_CONFIDENCE else "medium",
        "temporal": raw_conf.get("temporal", "medium") if raw_conf.get("temporal") in VALID_CONFIDENCE else "medium",
    }
    confidence["composite"] = _compute_composite_confidence(confidence)

    # Title — clean string, fall back to truncated description if missing/empty
    title = (raw.get("title") or "").strip()[:200]
    if not title:
        title = description[:80]

    # Estimated minutes — coerce to int 1-60, default 15
    em = raw.get("estimated_minutes")
    if isinstance(em, bool) or not isinstance(em, int) or em < 1 or em > 60:
        em = 15

    # v2.2: output_class — trust the LLM unless invalid; never fall back silently
    # to a class that doesn't match the type (post_processor will log mismatches
    # via classifier_invalid_output_class). The TYPE_TO_OUTPUT_CLASS table is
    # used only when the LLM omits the field entirely.
    raw_oc = raw.get("output_class")
    if raw_oc in VALID_OUTPUT_CLASSES:
        output_class = raw_oc
    else:
        output_class = TYPE_TO_OUTPUT_CLASS.get(ctype, OutputClass.user_commitment.value)

    # v2.2: counterparty fields (may be the "__internal__" sentinel)
    cp_name = (raw.get("counterparty_name") or "").strip() or None
    cp_id = (raw.get("counterparty_email_or_domain") or "").strip() or None
    ctx_label = (raw.get("context_label") or "").strip() or None

    # v2.2: relates_to_atomic_index — only meaningful for constraint atomics
    rti = raw.get("relates_to_atomic_index")
    if not isinstance(rti, int) or isinstance(rti, bool):
        rti = None

    # v2.2 R4: action_deadline_iso — string that loosely matches YYYY-MM-DD.
    # Anything else is dropped to None; the rule engine treats None as "no deadline".
    dl_raw = raw.get("action_deadline_iso")
    action_deadline_iso: Optional[str] = None
    if isinstance(dl_raw, str):
        candidate = dl_raw.strip()
        if len(candidate) >= 10 and candidate[:4].isdigit() and candidate[4] == '-' and candidate[7] == '-':
            action_deadline_iso = candidate[:10]

    # v2.4: is_vague — strict bool; anything else (truthy strings, ints) is false.
    raw_vague = raw.get("is_vague")
    is_vague = raw_vague is True

    # WOO Gate B: user_dependency — strict bool. Only False (explicit) suppresses;
    # missing / non-bool → None → treated as True downstream (fail-open).
    raw_dep = raw.get("user_dependency")
    user_dependency = raw_dep if isinstance(raw_dep, bool) else None

    # Detection v2.9 — ownership tag: strings trimmed, strict bool, confidence clamped to
    # 0-1. Anything malformed → None (fail-open downstream). Absent on pre-v2.9 fixtures.
    def _tag_str(key: str) -> Optional[str]:
        v = raw.get(key)
        return v.strip()[:120] if isinstance(v, str) and v.strip() else None
    project_label = _tag_str("project_label")
    project_owner = _tag_str("project_owner")
    raw_uio = raw.get("user_is_owner")
    user_is_owner = raw_uio if isinstance(raw_uio, bool) else None
    raw_oc = raw.get("ownership_confidence")
    try:
        ownership_confidence = (
            None if raw_oc is None or isinstance(raw_oc, bool)
            else max(0.0, min(1.0, float(raw_oc)))
        )
    except (TypeError, ValueError):
        ownership_confidence = None

    # Generated "why" rationale for the card (v2.8: all passes, not only counterparty).
    raw_why = raw.get("why")
    why = raw_why.strip()[:500] if isinstance(raw_why, str) and raw_why.strip() else None

    return DetectedCommitment(
        type=ctype,
        direction=direction,
        explicit_or_implicit=eoi,
        description=description,
        source_text=source_text,
        title=title,
        estimated_minutes=em,
        flags=flags,
        confidence=confidence,
        output_class=output_class,
        counterparty_name=cp_name,
        counterparty_email_or_domain=cp_id,
        context_label=ctx_label,
        relates_to_atomic_index=rti,
        atomic_index=atomic_index,
        action_deadline_iso=action_deadline_iso,
        is_vague=is_vague,
        user_dependency=user_dependency,
        why=why,
        project_label=project_label,
        project_owner=project_owner,
        user_is_owner=user_is_owner,
        ownership_confidence=ownership_confidence,
    )


_IDENTITY_BLOCK_RE = re.compile(
    r"USER IDENTITY \(v2\.[0-9.]+[\s\S]*?sender-as-actor case\)\.\n"
    r"(?:\nGATE 2 ORG MEMBER DISAMBIGUATION[\s\S]*?counterparty, not user\.\n)?",
    re.MULTILINE,
)


def rewrite_identity_block(prompt: str, new_block: str) -> str:
    """Surgically replace the rendered USER IDENTITY block inside a captured
    prompt. Used by /replay-orgchart to validate prior `not_mine` feedback rows
    against the v2.3 org-chart-augmented prompt without re-rendering everything.

    Returns the prompt unchanged if no identity block is found (e.g., the
    parent invocation was captured before v2.2 fixes shipped)."""
    new = (new_block or "").lstrip("\n")
    if new and not new.endswith("\n"):
        new += "\n"
    return _IDENTITY_BLOCK_RE.sub(new, prompt, count=1)


def parse_detection_response(text: str) -> CommitmentDetectionResult:
    """Pure parser: takes raw Gemini text, returns a structured result.

    Used by detect_commitments() in production and by the feedback dashboard's
    replay endpoint. Idempotent — call it on any captured responseText to get the
    same DetectedCommitment list.

    Returns an empty result with the raw text preserved on parse failure.
    """
    cleaned = text.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    json_match = re.search(r"\{[\s\S]*\}", cleaned)
    if not json_match:
        return CommitmentDetectionResult(commitments=[], raw_response=cleaned)

    try:
        data = json.loads(_repair_json(json_match.group(0)))
    except json.JSONDecodeError:
        return CommitmentDetectionResult(commitments=[], raw_response=cleaned)

    commitments = []
    for idx, raw in enumerate(data.get("commitments", [])):
        commitment = _validate_commitment(raw, atomic_index=idx)
        if commitment:
            commitments.append(commitment)
    return CommitmentDetectionResult(commitments=commitments, raw_response=cleaned)


async def detect_commitments(
    content: str,
    source_type: str,
    subject: str,
    from_address: str,
    to_address: str = "",
    cc_address: str = "",
    context_summary: str = "No prior context available.",
    user_name: Optional[str] = None,
    user_email: Optional[str] = None,
    user_role: Optional[str] = None,
    prior_turn: Optional[str] = None,
    existing_commitments: Optional[str] = None,
    capture: Optional[CaptureContext] = None,
    org_domains: Optional[List[str]] = None,
    channel: str = "inbound",
    user_identity: Optional[Dict[str, Any]] = None,
    detect_counterparty: bool = False,
    detect_outbound_delegation: bool = False,
    recipient_emails: Optional[List[str]] = None,
) -> CommitmentDetectionResult:
    """Detect commitments in source content using the Three-Gate Test.

    Args:
        content: New message content (quoted/forwarded text should be stripped)
        source_type: "Email" or "Meeting"
        subject: Subject line or meeting name
        from_address: Sender email
        to_address: Real To header of the message (falls back to the user's email
            at legacy call sites). v2.7: the prompt's RULE D reads actual To/Cc
            placement, so pass genuine headers wherever available.
        cc_address: Real Cc header ("" when none)
        context_summary: Pre-assembled context for the LLM
        user_name: Display name of the user we're detecting FOR (Fix 1)
        user_email: Email of the user we're detecting FOR (Fix 1)
        user_role: Free-text role description (Fix 1)
        prior_turn: Quote-stripped formatted text of the message being replied to (Fix 2)
        existing_commitments: Bulleted list of open commitments on this thread (Fix 3)
        capture: Optional CaptureContext to persist the (prompt, response) pair as
            a model_invocations row. None skips persistence (used by tests and
            ad-hoc callers).
        org_domains: v2.2 — user's org email domains. Used by the prompt's
            counterparty internal/external classification guidance. Falls back to
            the user's own domain only when omitted.
        channel: v2.2 — "inbound" (counterparty mail) or "outbound" (Kit acting
            on user's behalf). Drives Gate 2 inbound suppression in the prompt.

    Returns:
        CommitmentDetectionResult with list of detected commitments
    """
    current_date = datetime.now(timezone.utc).strftime("%Y-%m-%d (%A)")

    # Fall back to the user's own domain if no org list provided (matches the
    # gmail.py seeding behavior in process_detected_commitments). Never empty.
    if not org_domains:
        fallback = user_email.split("@", 1)[1] if user_email and "@" in user_email else "unknown.local"
        org_domains_str = fallback
    else:
        org_domains_str = ", ".join(org_domains)

    # v2.2 feature flag — Gate 2 inbound suppression is the one prompt instruction
    # that materially changes LLM output, so it is gated. The other v2.2 additions
    # (output_class, counterparty_*, context_label, relates_to_atomic_index) are
    # purely additive — the LLM emits them but downstream code ignores them when
    # ENABLE_COMPOSITION_V22 is off.
    gate2_block = GATE2_SUPPRESSION_BLOCK if settings.ENABLE_COMPOSITION_V22 else ""
    if detect_outbound_delegation:
        # Outbound Delegation pass: the user's OWN sent message — emit what the user has
        # now delegated/requested of others (counterparty "waiting on others").
        gate2_block = OUTBOUND_DELEGATION_EMIT_BLOCK
        # WOO Gate B — ask the model to flag WOOs the user isn't actually waiting on.
        if getattr(settings, "ENABLE_WOO_RESPONSIBILITY_GATE", False):
            gate2_block += WOO_DEPENDENCY_GATE_BLOCK
    elif detect_counterparty:
        # Counterparty new-record pass (Spec 2): emit what the other side owes the user
        # instead of suppressing sender-self-committing atomics.
        gate2_block = COUNTERPARTY_EMIT_BLOCK
        # Dark: fold one party's multi-part reply into a single WOO atomic (item: Maya/mpg).
        if getattr(settings, "ENABLE_COUNTERPARTY_CONSOLIDATION", False):
            gate2_block += COUNTERPARTY_CONSOLIDATION_BLOCK
        # WOO Gate B — flag "handled internally, nothing owed to the user" WOOs for suppression.
        if getattr(settings, "ENABLE_WOO_RESPONSIBILITY_GATE", False):
            gate2_block += WOO_DEPENDENCY_GATE_BLOCK
    elif settings.ENABLE_COMPOSITION_V22 and getattr(settings, "ENABLE_OUTBOUND_QUESTION_SUPPRESSION", False):
        # v2.4 (item 8a) — ships dark; enable only after the labeled eval passes.
        gate2_block += OUTBOUND_QUESTION_SUPPRESSION_BLOCK
    # Detection v2.9 — ownership tag on EVERY atomic, in every mode (plain inbound is the
    # one that matters: that's where a user commitment learns who owns the project).
    if getattr(settings, "ENABLE_DETECTION_OWNERSHIP_TAG", False):
        gate2_block += OWNERSHIP_TAG_BLOCK

    # v2.2 Detection Fixes — User Identity block is only emitted when the
    # ENABLE_DETECTION_V22_FIXES flag is on AND a structured identity object
    # was passed. Falls back to empty string otherwise so legacy callers don't
    # see Gate 2 behavior change.
    identity_block = ""
    if getattr(settings, "ENABLE_DETECTION_V22_FIXES", False) and user_identity:
        # Scope the org-chart directory to members actually referenced in this
        # email's headers / new content / prior turn. Keeps the prompt small
        # when the user's chart has 50+ entries.
        relevant_text = " ".join(filter(None, [
            from_address, to_address, cc_address, subject, content, prior_turn or "",
        ]))
        identity_block = _format_user_identity_block(user_identity, relevant_text=relevant_text)

    prompt = COMMITMENT_DETECTION_PROMPT.format(
        current_date=current_date,
        user_name=user_name or "unknown",
        user_email=user_email or "unknown",
        user_role=user_role or "user",
        org_domains=org_domains_str,
        user_identity_block=identity_block,
        context_summary=context_summary,
        prior_turn=prior_turn or "(no prior turn — this is the first message in the thread, or none was fetched)",
        existing_commitments=existing_commitments or "None",
        source_type=source_type,
        channel=channel,
        subject=subject,
        from_address=from_address,
        to_address=to_address,
        cc_address=cc_address or "(none)",
        content=content[:3000],  # Limit content length
        gate2_suppression_block=gate2_block,
    )
    ownership_tag_on = bool(getattr(settings, "ENABLE_DETECTION_OWNERSHIP_TAG", False))
    prompt_version = OWNERSHIP_TAG_PROMPT_VERSION if ownership_tag_on else COMMITMENT_DETECTION_PROMPT_VERSION
    # Gate B key goes in first so the ownership keys still land directly after the anchor
    # (and the Gate B key right after them).
    if WOO_DEPENDENCY_GATE_BLOCK in gate2_block:
        prompt = prompt.replace(_OWNERSHIP_SCHEMA_ANCHOR, _OWNERSHIP_SCHEMA_ANCHOR + DEPENDENCY_SCHEMA_KEYS, 1)
    if ownership_tag_on:
        prompt = prompt.replace(_OWNERSHIP_SCHEMA_ANCHOR, _OWNERSHIP_SCHEMA_ANCHOR + OWNERSHIP_SCHEMA_KEYS, 1)

    response_text: Optional[str] = None
    success = True
    error_message: Optional[str] = None
    model_name: Optional[str] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    result: CommitmentDetectionResult

    try:
        response = _generate(prompt)
        response_text = response.text
        model_name = response.model_name
        latency_ms = response.latency_ms
        prompt_tokens = response.prompt_tokens
        response_tokens = response.response_tokens
        logger.info("Commitment detection response", response_chars=len(response_text))

        result = parse_detection_response(response_text)
        if not result.commitments and not result.raw_response:
            logger.warning("No JSON in commitment detection response")
        else:
            logger.info("Commitments detected", count=len(result.commitments))
        # v2.6 post-filter: demote counterparty atomics naming a party who isn't
        # actually on this message, or inverting direction (internal → external).
        _sanity_check_counterparty_atomics(
            result.commitments,
            from_address=from_address,
            recipient_emails=recipient_emails,
            org_domains=org_domains or [],
            channel=channel,
        )
    except Exception as e:
        success = False
        error_message = str(e)
        logger.error("Error in commitment detection", error=error_message)
        result = CommitmentDetectionResult(commitments=[], raw_response=response_text)

    if capture is not None:
        row = write_invocation_row(
            capture.db,
            user_id=capture.user_id,
            call_site="detect_commitments",
            prompt_version=prompt_version,
            prompt_text=prompt,
            response_text=response_text,
            model_name=model_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            response_tokens=response_tokens,
            success=success,
            error_message=error_message,
            email_processed_id=capture.email_processed_id,
            meeting_processed_id=capture.meeting_processed_id,
            commitment_id=capture.commitment_id,
        )
        if row is not None:
            result.invocation_id = row.id

    return result
