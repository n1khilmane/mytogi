"""Prompt for the Project Architecture classifier (handoff spec "Classifier input contract").

Three inputs, always the same shape: the parties, the request, and context. Domains are
rendered from taxonomy.py; layer/mode carry definitions, and parse() validates every value.

v2 (Oct 2026): v1 scored domain 64% / mode 55% on the spec's eleven worked examples. The
misses were systematic, not noise (temperature 0 reproduces them), so v2 adds the rules the
worked examples rely on: buyer direction (vendor vs customer), channel partners, where a
selling policy belongs, CRM hygiene, Run-vs-Build for standing deliverables, Decide only with
authority, Administration for lookups, and vendors never being relationships. Regression-check
with tests/run_architecture_classifier_eval.py before changing anything here.
"""
from app.services.architecture.taxonomy import DOMAINS, subtypes_for

PROMPT_VERSION = "arch-classifier-v2"


def _domain_block() -> str:
    return "\n".join(f"- {d}: {', '.join(subtypes_for(d))}" for d in DOMAINS)


PROMPT = """You classify one commitment (a piece of work one person owes another) for the commercial
team of a B2B hardware company. Decide five judgments. Use ONLY the values listed. Pick exactly one
value per field. Use "Other" only when you are confident nothing fits, with a one-line reason. If you
cannot tell, return null for that field — null means "not yet classified" and is better than a guess.

Purpose clauses ("before they commit", "so we can use it", "so Thursday's review runs clean", "I owe
them an answer on the 15th") are the strongest signal — read them first. An internal ask that exists
to serve a customer, partner or deal inherits that deal's domain and initiative.

DOMAIN › SUBTYPE (subtype must belong to the chosen domain; Domain-wide = spans the whole domain):
{domains}
- Other: Other

Domain rules:
- Direction. Customer Success and Expansion is about the company's own customers. When the company is
  the buyer — a vendor invoices us, renews our subscription, sells us a tool or data — it is
  Commercial Operations › Tools and vendors, never Customer Success.
- Channel partners — distributors, resellers, OEMs, integrators — belong to Channel and Partnerships
  whatever the topic: their pricing, terms, lead times, orders and demo units all live there. Cues
  that the other party is a partner, not a customer: a purchasing manager planning a year's volumes,
  volume tiers, an existing supply or framework agreement, buying to resell or integrate, the holder
  being responsible for partner relationships. A party buying for its own use is a customer
  (Opportunity Conversion, then Customer Success after the sale).
- Within Opportunity Conversion: building or sending the quote, lead time or price list is Quoting
  and pricing; haggling after the quote — a price match, a discount to close, terms to sign — is
  Negotiation and closing. Within Channel and Partnerships: a partner's standing agreement — its
  tiers, terms, next year's prices — is Agreements and terms; everyday price lists, training and
  sales material for partners are Partner pricing and enablement.
- Commercial Operations covers only the team's own tooling, data systems, vendors, planning and
  organisation. A rule or policy about selling (discount authority, pricing, qualification criteria)
  belongs to the domain it governs — a discount-authority rule is Opportunity Conversion › Quoting
  and pricing.
- Keeping deal records current (CRM stages, next steps, pipeline data before a review) is
  Opportunity Conversion › Domain-wide. Commercial Operations › Data and systems is for the system
  itself (fields, integrations, migrations), not for the deal data in it.

LAYER — which aspect of the work (from the artifact type):
- Strategy: direction, priorities, a plan, policy, rule or recommendation that applies beyond one
  deal (a discount-authority rule for all deals; deciding whether to keep, resize or drop a tool or
  subscription)
- Design: workflows, systems, process, tooling, enablement — including keeping CRM / pipeline data
  current before a review
- Execution: the external-facing work itself and the calls made inside one deal (quotes, lead
  times, replies to customers, demos, negotiating, sending collateral, approving a discount for one
  deal)
- People: hiring, roles, compensation, coaching
- Administration: invoices, contracts, filings, scheduling, expenses, and looking up what an existing
  agreement or record says — nothing is different afterwards except a record filed or a number read.
  Paying a vendor invoice is Administration; choosing whether to renew the vendor is Strategy.
- Other

MODE — structure, not topic. Judge from the holder's side:
- Run: recurs, or is the standing work of the holder's role with no end state — quotes, lead times,
  availability, sending existing collateral, replying, negotiating, relaying or asking for an
  approval, answering a question whose answer already exists. Producing a document is still Run when
  producing such documents is the job.
- Build: creates something the company did not have — a rule, policy, process, document, feature;
  reviewing a draft is Build
- Fix: restores a prior state after a failure
- Decide: the holder has the authority to make a choice others wait on — approve/decline, confirm or
  set terms, prices or tiers for a period that is not yet fixed (next year's pricing, whether an
  agreement's tiers continue), keep/change/cancel a vendor or subscription, "sign off so we can use
  it". A vendor's renewal notice with a deadline to change or cancel ("otherwise it auto-renews") is
  a decision the holder owes: Decide, layer Strategy — not paperwork. Asking someone else for a
  decision, or relaying a customer's ask upward, is Run. A decision already announced in the message
  ("Approved", "going forward…") is not the commitment — the write-up or rollout promised alongside
  it is Build.
- Other

INITIATIVE — what is this about? A customer, partner or deal = relationship; something to be
finished (a write-up, a decision with a deadline, a launch) = project; a standing responsibility that
keeps recurring (pipeline hygiene, a weekly review) = operation. Tie-break: customer / partner / deal
first, then end state, then standing responsibility. Vendors we buy from are never relationships: a
renewal or tool decision with a deadline is a project. Membership keys off the deliverable, not the
topic. Name it the way people at the company would (for
a relationship: the company, plus the deal if any).

PARTIES
Sender: {sender}
Holder (who will do it): {holder}
Owed to: {owed_to}
Holder's role and responsibilities: {holder_profile}

REQUEST
Subject: {subject}
Commitment: {title}
Source text: {source_text}

CONTEXT
Live context / deal: {context}
Recurring ask from this sender: {recurring}

Return ONLY JSON:
{{"domain": str|null, "subtype": str|null, "layer": str|null, "mode": str|null,
  "initiative_type": "relationship"|"project"|"operation"|"other"|null, "initiative_name": str|null,
  "other_reasons": {{"<field>": "<one line>"}}, "confidence": "high"|"medium"|"low"}}
""".replace("{domains}", _domain_block())
