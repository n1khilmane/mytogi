"""Generate the synthetic golden manifests in tests/fixtures/golden/.

The production harvest (scripts/harvest/) wrote ~1,200 labelled cases pulled
from pilot inboxes. Those never leave the private repo. This generator writes a
small, fully invented corpus with the exact same record schema, so the eval
runner (`pytest -m eval` / tests/eval_runner.py), the harvest tooling and the
parser tests all run end to end on public data.

    python -m scripts.synthetic.gen_golden_fixtures      # from backend/

Deterministic: ids are hashes of the case text.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
OUT_DIR = BACKEND_DIR / "tests" / "fixtures" / "golden"

ORG = "lumen-instruments.example"
ACCOUNTS = [f"alex.rivera@{ORG}", f"sam.okafor@{ORG}"]
DETECT_PV = "detect_v2_4_orgchart"


def _h(text: str, n: int = 16) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:n]


def _uuid(text: str) -> str:
    return str(uuid.UUID(hashlib.md5(text.encode()).hexdigest()))


def _fence(obj) -> str:
    return "```json\n" + json.dumps(obj, indent=2) + "\n```"


# (subject, from, body, [commitment titles], label)  label: tp | fp | tn
DETECT_CASES = [
    ("Pricing sheet", "Dana Whitfield <dana@acme-photonics.example>",
     "Hi Alex, could you send the updated pricing sheet by Friday? Legal will confirm terms by Wednesday.",
     ["Send updated pricing sheet to Dana"], "tp"),
    ("Demo follow-up", "Tom Becker <tom@corvid-optics.example>",
     "Thanks for the demo. Can you share the spec sheet for the 4-channel unit?",
     ["Share 4-channel spec sheet with Tom"], "tp"),
    ("Re: quote", "Priya Shah <priya@vector-labs.example>",
     "We need the revised quote before our budget meeting on the 14th.",
     ["Send revised quote to Priya before the 14th"], "tp"),
    ("Intro call", "Marco Bianchi <marco.bianchi@lumen-instruments.example>",
     "Alex, please set up an intro call with the Globex team next week.",
     ["Set up intro call with Globex"], "tp"),
    ("Contract redlines", "Lena Ortiz <lena@globex-research.example>",
     "Attached are our redlines. Please review and send back your comments.",
     ["Review Globex contract redlines"], "tp"),
    ("Webinar invite", "Example Events <events@news.example>",
     "Join our free webinar on lab automation. Register now!", [], "tn"),
    ("Your receipt", "billing@saas.example", "Thanks for your payment of $49.00.", [], "tn"),
    ("Lunch?", "Hana Sato <hana.sato@lumen-instruments.example>", "Want to grab lunch at 12?", [], "tn"),
    ("FYI: org update", "Omar Haddad <omar.haddad@lumen-instruments.example>",
     "Sharing the updated org chart for visibility. No action needed.", [], "tn"),
    ("Newsletter", "Photonics Weekly <hello@weekly.example>", "This week in photonics...", [], "tn"),
    ("Re: install date", "Ken Mori <ken@nova-university.example>",
     "Great, we'll be ready for the install on the 3rd.",
     ["Prepare for install on the 3rd"], "fp"),
    ("Thanks!", "Dana Whitfield <dana@acme-photonics.example>", "Thanks Alex, got it.",
     ["Follow up with Dana"], "fp"),
]

COMPLETION_CASES = [
    ("Send updated pricing sheet to Dana", "Re: Pricing sheet", "Alex Rivera <alex.rivera@lumen-instruments.example>",
     "Hi Dana, attached is the updated pricing sheet as promised.", "completed", "tp", 0.95),
    ("Share 4-channel spec sheet with Tom", "Re: Demo follow-up", "Alex Rivera <alex.rivera@lumen-instruments.example>",
     "Tom, spec sheet attached. Let me know if you need anything else.", "completed", "tp", 0.92),
    ("Send revised quote to Priya", "Re: quote", "Alex Rivera <alex.rivera@lumen-instruments.example>",
     "Priya, working on the quote now, will have it to you Monday.", "dismissed", "fp", 0.1),
    ("Set up intro call with Globex", "Re: Intro call", "Alex Rivera <alex.rivera@lumen-instruments.example>",
     "Marco, I'm still waiting to hear back from Globex on times.", "dismissed", "fp", 0.05),
    ("Review Globex contract redlines", "Re: Contract redlines", "Alex Rivera <alex.rivera@lumen-instruments.example>",
     "Lena, comments on the redlines are inline in the attached doc.", "completed", "tp", 0.9),
    ("Book Q3 business review", "Weekend plans", "Alex Rivera <alex.rivera@lumen-instruments.example>",
     "Anyone up for hiking on Saturday?", "dismissed", "unlabeled", 0.02),
]

COUNTERPARTY_CASES = [
    ("Re: Pricing sheet", "Dana Whitfield <dana@acme-photonics.example>",
     "Following up - any update on the pricing sheet?", "captured", 0.9),
    ("Re: install", "Ken Mori <ken@nova-university.example>",
     "We also need the training session scheduled before install.", "gap", 0.9),
    ("PO number", "Lena Ortiz <lena@globex-research.example>",
     "Our PO number is EX-1001; please reference it on the invoice.", "gap", 0.95),
    ("Re: spec sheet", "Tom Becker <tom@corvid-optics.example>",
     "Got the spec sheet, thanks. Will review with the team.", "captured", 0.9),
]

OUTBOUND_CASES = [
    ("Re: install", "Alex Rivera <alex.rivera@lumen-instruments.example>", "Ken Mori <ken@nova-university.example>",
     "Ken, could you confirm the room dimensions by Thursday?", "tp"),
    ("Pricing", "Alex Rivera <alex.rivera@lumen-instruments.example>", "Dana Whitfield <dana@acme-photonics.example>",
     "Dana, can you send over your PO once legal signs off?", "tp"),
    ("Thanks", "Alex Rivera <alex.rivera@lumen-instruments.example>", "Tom Becker <tom@corvid-optics.example>",
     "Thanks Tom, great meeting today.", "tn"),
]


def _label(label: str):
    return {
        "tp": {"source": "commitment_status", "derived_verdict": "true_positive", "label_tier": "strong"},
        "fp": {"source": "closure_suppressed", "derived_verdict": "false_positive", "label_tier": "strong"},
        "tn": {"source": "absence", "derived_verdict": "true_negative_presumed", "label_tier": "weak"},
        "unlabeled": {"source": "none", "derived_verdict": "unlabeled", "label_tier": "none"},
    }[label]


def _base(flow: str, key: str, account: str, pv: str, raw: str, label: str, sub_flow=None):
    return {
        "case_id": f"{flow}_{_h(key, 8)}",
        "flow": flow,
        "sub_flow": sub_flow,
        "account": account,
        "invocation_id": _uuid(key),
        "prompt_version": pv,
        "gmail_message_id": _h(key + "m"),
        "gmail_thread_id": _h(key + "t"),
        "raw_response": raw,
        "semiauto_label": _label(label),
        "human_verified": False,
        "review_notes": "synthetic",
    }


def _detect_rows(flow: str, cases, *, channel="inbound"):
    rows = []
    for i, (subject, sender, body, titles, label) in enumerate(cases):
        account = ACCOUNTS[i % 2]
        commitments = [{"type": "response", "output_class": "user_commitment", "direction": "made",
                        "title": t, "source_text": body[:80]} for t in titles]
        row = _base(flow, f"{flow}{subject}{body}", account, DETECT_PV, _fence({"commitments": commitments}), label)
        row["email"] = {"subject": subject, "from": sender, "to": account, "body": body, "channel": channel}
        row["detected_commitments"] = [
            {"commitment_id": _uuid(t), "title": t, "output_class": "user_commitment",
             "label_source": _label(label)["source"],
             "verdict": _label(label)["derived_verdict"]} for t in titles
        ]
        rows.append(row)
    return rows


def build() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    out["commitment_detection_manifest.jsonl"] = _detect_rows("commitment_detection", DETECT_CASES)
    out["counterparty_new_record_manifest.jsonl"] = _detect_rows("counterparty_new_record", DETECT_CASES[:6])
    out["outbound_delegation_manifest.jsonl"] = []
    for i, (subject, sender, to, body, label) in enumerate(OUTBOUND_CASES):
        account = ACCOUNTS[0]
        titles = [] if label == "tn" else [f"Waiting on: {body[:40]}"]
        row = _base("outbound_delegation", f"ob{subject}{body}", account, DETECT_PV,
                    _fence({"commitments": [{"type": "received", "output_class": "waiting_on_others",
                                             "title": t} for t in titles]}), label)
        row["email"] = {"subject": subject, "from": sender, "to": to, "body": body, "channel": "outbound"}
        out["outbound_delegation_manifest.jsonl"].append(row)

    out["completion_manifest.jsonl"] = []
    for i, (title, subject, sender, body, status, label, conf) in enumerate(COMPLETION_CASES):
        account = ACCOUNTS[0]
        raw = json.dumps({"match_confidence": conf, "coverage": "full" if conf > 0.5 else "none",
                          "reasoning": "Synthetic case."})
        row = _base("completion", f"c{title}{body}", account, "completion_v1", raw, label)
        row["email"] = {"subject": subject, "from": sender, "to": "counterparty@acme-photonics.example",
                        "body": body, "prior_turn": None}
        row["evaluated_commitment"] = {
            "commitment_id": _uuid(title), "title": title, "description": title, "source_text": title,
            "status": status, "counterparty_name": "Dana Whitfield",
            "counterparty_email_or_domain": "acme-photonics.example",
        }
        out["completion_manifest.jsonl"].append(row)

    out["counterparty_manifest.jsonl"] = []
    for subject, sender, body, decision, conf in COUNTERPARTY_CASES:
        raw = _fence({"decision": decision, "confidence": conf, "reasoning": "Synthetic case."})
        row = _base("counterparty", f"cp{subject}{body}", ACCOUNTS[0], "coverage_gate_v1", raw, "unlabeled",
                    sub_flow="coverage_gate")
        row["email"] = {"subject": subject, "from": sender, "body": body}
        row["evaluation_decisions"] = [{"commitment_id": None, "decision": "coverage_gate", "confidence": conf,
                                        "downstream_outcome": None, "coverage_gate_decision": decision}]
        out["counterparty_manifest.jsonl"].append(row)

    out["prompt_samples.jsonl"] = prompt_samples()
    return out


# --- prompt samples: one per (callSite, promptVersion), framed like the real templates ----

_DETECT_FRAME = (
    "You are Togi's commitment detector. (synthetic sample - prompt_version={pv})\n{mode}\n"
    "CONTEXT:\nUser: Alex Rivera <alex.rivera@lumen-instruments.example>\nActive deals: Acme Photonics\n\n"
    "SOURCE:\nType: email\nChannel: {channel}\nSubject: {subject}\nFrom: {sender}\nTo: {to}\n\n"
    "NEW CONTENT (analyze only this, not quoted history):\n{body}\n\n"
    "DETECTION: Apply the Three-Gate Test to every candidate.\n"
)
_COMPLETION_FRAME = (
    "You decide whether an email closes an open commitment. (synthetic sample - prompt_version=completion_v1)\n"
    "COMMITMENT:\nSend updated pricing sheet to Dana\n\n"
    "EMAIL SIGNAL:\nSubject: Re: Pricing sheet\nFrom: alex.rivera@lumen-instruments.example\n"
    "To: dana@acme-photonics.example\nBody:\nHi Dana, attached is the updated pricing sheet as promised.\n\n"
    "PRIOR THREAD CONTEXT (most recent inbound):\nCould you send the updated pricing sheet by Friday?\n\n"
    "DECISION FRAMEWORK:\n1. ...\n"
)
_COUNTERPARTY_FRAME = (
    "You evaluate a counterparty message. (synthetic sample - prompt_version={pv})\n\n"
    "TRIGGERING MESSAGE:\n- From: Dana Whitfield <dana@acme-photonics.example>\n"
    "- To: alex.rivera@lumen-instruments.example\n- Subject: Re: Pricing sheet\n- Date: 2026-07-14\n"
    "- Body (truncated to 2000 chars):\nFollowing up - any update on the pricing sheet?\n\n{tail}\n"
)


def prompt_samples() -> list[dict]:
    rows = []
    detect_versions = [
        ("detect_v2", ""), ("detect_v2_2_identity", ""), ("detect_v2_3_orgchart", ""),
        ("detect_v2_3_spam_guard", ""), ("detect_v2_4_orgchart", ""),
        ("detect_v2_5_outbound_question", "OUTBOUND DELEGATION MODE"),
    ]
    for pv, mode in detect_versions:
        outbound = bool(mode)
        rows.append({"callSite": "detect_commitments", "promptVersion": pv, "promptText": _DETECT_FRAME.format(
            pv=pv, mode=mode, channel="outbound" if outbound else "inbound",
            subject="Re: install" if outbound else "Pricing sheet",
            sender="alex.rivera@lumen-instruments.example" if outbound else "Dana Whitfield <dana@acme-photonics.example>",
            to="Ken Mori <ken@nova-university.example>" if outbound else "alex.rivera@lumen-instruments.example",
            body="Ken, could you confirm the room dimensions by Thursday?" if outbound
            else "Hi Alex, could you send the updated pricing sheet by Friday?")})
    rows.append({"callSite": "detect_completion", "promptVersion": "completion_v1", "promptText": _COMPLETION_FRAME})
    rows.append({"callSite": "counterparty_evaluator.coverage_gate", "promptVersion": "coverage_gate_v1",
                 "promptText": _COUNTERPARTY_FRAME.format(pv="coverage_gate_v1", tail="Decide: captured or gap.")})
    rows.append({"callSite": "counterparty_evaluator.per_record", "promptVersion": "counterparty_eval_v1",
                 "promptText": _COUNTERPARTY_FRAME.format(pv="counterparty_eval_v1",
                                                          tail="OPEN COUNTERPARTY RECORDS:\n1. Pricing sheet")})
    return rows


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, rows in build().items():
        with (OUT_DIR / name).open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{name}: {len(rows)}")


if __name__ == "__main__":
    main()
