"""Strip quoted/forwarded text blocks from an email body.

Pure regex-based, no external deps. Conservative — keeps content before the
first marker, drops everything from that marker onward. Idempotent.

Used by `thread_context.fetch_prior_turn` to clean a prior message before
injecting it into the commitment-detector prompt.
"""
from __future__ import annotations

import re

# Markers — order matters. We strip at the FIRST one that hits.
_QUOTE_MARKERS = (
    # Gmail / generic reply chain — "On Mon, Apr 25, 2026 at 9:14 AM, Foo <foo@bar.com> wrote:"
    re.compile(
        r"^On\s+.{1,200}\s+wrote:\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    # Outlook style original-message separator
    re.compile(
        r"^[\s>]*-{3,}\s*Original\s+Message\s*-{3,}\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    # Gmail forward header
    re.compile(
        r"^[\s>]*-{3,}\s*Forwarded\s+message\s*-{3,}\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    # Outlook explicit "From: foo@bar.com / Sent: ... / To: ... / Subject: ..." block
    re.compile(
        r"^From:\s+.{1,300}$\s*^Sent:\s+.{1,200}$",
        re.IGNORECASE | re.MULTILINE,
    ),
)

# Lines starting with optional whitespace + ">" (quoted content marker).
_QUOTED_LINE_RE = re.compile(r"^[\s]*>", re.MULTILINE)


def _truncate_at_first_marker(body: str) -> str:
    """Return everything before the first quote marker; full body if no marker."""
    earliest_idx: int | None = None
    for pattern in _QUOTE_MARKERS:
        match = pattern.search(body)
        if match is None:
            continue
        if earliest_idx is None or match.start() < earliest_idx:
            earliest_idx = match.start()
    if earliest_idx is None:
        return body
    return body[:earliest_idx]


def _drop_quoted_prefix_lines(body: str) -> str:
    """Remove lines that begin with `>` (the standard inline-quote marker)."""
    return "\n".join(
        line for line in body.splitlines()
        if not _QUOTED_LINE_RE.match(line)
    )


def strip_quoted_lines(body: str) -> str:
    """Remove quoted/forwarded text blocks from an email body.

    Behavior:
      1. Truncate at the first reply/forward marker (Gmail "On … wrote:",
         Outlook "Original Message", "Forwarded message", or
         Outlook's "From: / Sent:" header pair).
      2. From the remainder, drop lines that begin with `>`.
      3. Collapse runs of blank lines down to a single blank line and trim.

    Idempotent: stripping twice returns the same string as stripping once.
    Returns the input unchanged when no markers are present.
    """
    if not body:
        return body

    truncated = _truncate_at_first_marker(body)
    no_quotes = _drop_quoted_prefix_lines(truncated)
    # Collapse 3+ blank lines into one
    cleaned = re.sub(r"\n{3,}", "\n\n", no_quotes)
    return cleaned.strip()
