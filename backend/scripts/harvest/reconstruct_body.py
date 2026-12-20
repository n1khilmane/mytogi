"""Reconstruct email content from captured ModelInvocation.promptText.

Raw email bodies are never stored (privacy design) — the only durable copy of
what the model saw is inside the prompt itself. Each detection prompt template
brackets the email block with stable anchors; one parser per call site.

If a prompt template changes upstream, these regexes fail LOUDLY (return None)
— tests/test_harvest_parsers.py pins them against real captured prompts.
"""
import re
from typing import Optional

# detect_commitments (detect_v2_* family):
#   SOURCE:\nType: ..\nChannel: ..\nSubject: ..\nFrom: ..\nTo: ..
#   NEW CONTENT (analyze only this — quoted/forwarded text is context, not input):\n{body}
#   \n\nDETECTION: Apply the Three-Gate Test
_DETECT_RE = re.compile(
    r"SOURCE:\n"
    r"Type: (?P<source_type>[^\n]*)\n"
    r"Channel: (?P<channel>[^\n]*)\n"
    r"Subject: (?P<subject>[^\n]*)\n"
    r"From: (?P<from_addr>[^\n]*)\n"
    r"To: (?P<to_addr>[^\n]*)\n"
    r"(?:Cc: (?P<cc>[^\n]*)\n)?"
    r"\nNEW CONTENT \(analyze only this[^)]*\):\n"
    r"(?P<body>.*?)"
    r"\n\nDETECTION: Apply the Three-Gate Test",
    re.DOTALL,
)

# detect_completion (completion_v1):
#   EMAIL SIGNAL:\nSubject: ..\nFrom: ..\nTo: ..\nBody:\n{body}
#   \n\nPRIOR THREAD CONTEXT (…):\n{prior_turn}\n\nDECISION FRAMEWORK:
_COMPLETION_RE = re.compile(
    r"EMAIL SIGNAL:\n"
    r"Subject: (?P<subject>[^\n]*)\n"
    r"From: (?P<from_addr>[^\n]*)\n"
    r"To: (?P<to_addr>[^\n]*)\n"
    r"Body:\n"
    r"(?P<body>.*?)"
    r"\n\nPRIOR THREAD CONTEXT[^\n]*:\n"
    r"(?P<prior_turn>.*?)"
    r"\n\nDECISION FRAMEWORK:",
    re.DOTALL,
)

# counterparty_evaluator.* (responsibility_gate / per_record / coverage_gate):
#   TRIGGERING MESSAGE:\n- From: ..[\n- To: ..][\n- Subject: ..][\n- Date: ..]
#   \n- Body (truncated ...):\n{body}\n\n<next section>
_COUNTERPARTY_RE = re.compile(
    r"TRIGGERING MESSAGE:\n"
    r"- From: (?P<from_addr>[^\n]*)\n"
    r"(?:- To: (?P<to_addr>[^\n]*)\n)?"
    r"- Subject: (?P<subject>[^\n]*)\n"
    r"(?:- Date: (?P<sent_date>[^\n]*)\n)?"
    r"- Body \(truncated[^)]*\):\n"
    r"(?P<body>.*?)"
    r"\n\n(?:Decide:|OPEN COUNTERPARTY RECORDS|CURRENT COUNTERPARTY RECORDS)",
    re.DOTALL,
)

_PARSERS = {
    "detect_commitments": _DETECT_RE,
    "detect_completion": _COMPLETION_RE,
    "counterparty_evaluator.per_record": _COUNTERPARTY_RE,
    "counterparty_evaluator.coverage_gate": _COUNTERPARTY_RE,
    "counterparty_evaluator.responsibility_gate": _COUNTERPARTY_RE,
}

# Prompt-injected mode fingerprints for detect_commitments (mirrors the blocks
# appended in commitment_detector.py — used to tag which detection pass a
# captured invocation belongs to).
_MODE_FINGERPRINTS = (
    ("OUTBOUND DELEGATION MODE", "outbound_delegation"),
    ("COUNTERPARTY DETECTION MODE", "counterparty"),
)


def detect_mode(call_site: str, prompt_text: str) -> Optional[str]:
    if call_site != "detect_commitments":
        return None
    for fingerprint, mode in _MODE_FINGERPRINTS:
        if fingerprint in prompt_text:
            return mode
    return "normal"


def parse_prompt(call_site: str, prompt_text: str) -> Optional[dict]:
    """Extract the email block from a captured prompt.

    Returns {subject, from_addr, to_addr, body, ...} or None when the template
    doesn't match (caller should count and report these — silence hides drift).
    """
    pattern = _PARSERS.get(call_site)
    if pattern is None:
        return None
    match = pattern.search(prompt_text)
    if match is None:
        return None
    parsed = {k: (v.strip() if isinstance(v, str) else v) for k, v in match.groupdict().items()}
    parsed["mode"] = detect_mode(call_site, prompt_text)
    return parsed
