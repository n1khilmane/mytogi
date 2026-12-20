"""Org-chart parsers.

Three input formats, one canonical output:
- JSON: flat list or nested tree (Lumen shape with `children`)
- HTML: extract the `const orgData = {...};` JS literal and parse as JSON
- CSV: header row `name,email,title,manager_email,dept` (manager_email + dept optional)

All parsers normalise to the same dict shape: {name,email,title,managerEmail,dept}.
Email is lowercased + stripped; rows without a non-empty email are dropped (we
need the email for the Gate 2 lookup).
"""
from __future__ import annotations

import csv
import io
import json
import re
from typing import Any, Dict, Iterable, List, Optional, TypedDict

MAX_MEMBERS = 500
MAX_RAW_BYTES = 1_000_000  # 1 MB


class OrgChartParseError(ValueError):
    """Raised when an upload can't be parsed into at least one valid member."""


class Member(TypedDict, total=False):
    name: str
    email: str
    title: Optional[str]
    managerEmail: Optional[str]
    dept: Optional[str]


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------

def parse_json(text: str) -> List[Member]:
    """Parse JSON text. Accepts either a flat array of members or the nested-tree
    Lumen shape; for the tree shape, `managerEmail` is derived from each
    node's parent email."""
    if len(text) > MAX_RAW_BYTES:
        raise OrgChartParseError(f"upload exceeds {MAX_RAW_BYTES} bytes")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise OrgChartParseError(f"invalid JSON: {e}") from e

    members: List[Member] = []
    if isinstance(data, list):
        for raw in data:
            m = _coerce_flat(raw)
            if m is not None:
                members.append(m)
    elif isinstance(data, dict):
        _walk_tree(data, parent_email=None, out=members)
    else:
        raise OrgChartParseError("JSON root must be an object or array")

    return _finalise(members)


def _coerce_flat(raw: Any) -> Optional[Member]:
    if not isinstance(raw, dict):
        return None
    email = _norm_email(raw.get("email"))
    name = _norm_str(raw.get("name"))
    if not email or not name:
        return None
    return {
        "name": name,
        "email": email,
        "title": _norm_str(raw.get("title")) or None,
        "managerEmail": _norm_email(raw.get("managerEmail") or raw.get("manager_email")) or None,
        "dept": _norm_str(raw.get("dept") or raw.get("department")) or None,
    }


def _walk_tree(node: Dict[str, Any], parent_email: Optional[str], out: List[Member]) -> None:
    email = _norm_email(node.get("email"))
    name = _norm_str(node.get("name"))
    if email and name:
        out.append({
            "name": name,
            "email": email,
            "title": _norm_str(node.get("title")) or None,
            "managerEmail": parent_email,
            "dept": _norm_str(node.get("dept") or node.get("department")) or None,
        })
    for child in node.get("children", []) or []:
        if isinstance(child, dict):
            _walk_tree(child, parent_email=email or parent_email, out=out)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

# Capture `const orgData = { ... };` JS object literal. Greedy match to the
# final `};` works for the Lumen file because the literal is at the top of
# the <script> block and isn't followed by another `};`. If we ever see HTML
# with multiple literals we can swap to a brace-counter.
_ORG_DATA_RE = re.compile(
    r"const\s+orgData\s*=\s*(\{[\s\S]*?\})\s*;",
    re.MULTILINE,
)


def parse_html(text: str) -> List[Member]:
    if len(text) > MAX_RAW_BYTES:
        raise OrgChartParseError(f"upload exceeds {MAX_RAW_BYTES} bytes")
    match = _ORG_DATA_RE.search(text)
    if not match:
        raise OrgChartParseError(
            "no `const orgData = {...};` literal found. "
            "Upload JSON or CSV instead, or paste the orgData literal manually."
        )
    js_literal = match.group(1)
    # JS object literals use bareword keys + trailing commas; JSON does not.
    # Quote bareword keys (id:, name:, etc.) and strip trailing commas before
    # array/object closers.
    normalised = _js_object_to_json(js_literal)
    return parse_json(normalised)


_BAREWORD_KEY_RE = re.compile(r"(?P<pre>[{,]\s*)(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:")
_TRAILING_COMMA_RE = re.compile(r",(\s*[\]}])")


def _js_object_to_json(literal: str) -> str:
    quoted = _BAREWORD_KEY_RE.sub(lambda m: f'{m.group("pre")}"{m.group("key")}":', literal)
    return _TRAILING_COMMA_RE.sub(r"\1", quoted)


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

_CSV_REQUIRED = {"name", "email"}
_CSV_KNOWN = {"name", "email", "title", "manager_email", "dept", "department"}


def parse_csv(text: str) -> List[Member]:
    if len(text) > MAX_RAW_BYTES:
        raise OrgChartParseError(f"upload exceeds {MAX_RAW_BYTES} bytes")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise OrgChartParseError("CSV has no header row")
    headers = {h.strip().lower() for h in reader.fieldnames if h}
    missing = _CSV_REQUIRED - headers
    if missing:
        raise OrgChartParseError(
            f"CSV missing required columns: {sorted(missing)}. "
            f"Required: name,email. Optional: title, manager_email, dept."
        )

    members: List[Member] = []
    for row in reader:
        canonical = {(k or "").strip().lower(): v for k, v in row.items()}
        email = _norm_email(canonical.get("email"))
        name = _norm_str(canonical.get("name"))
        if not email or not name:
            continue
        members.append({
            "name": name,
            "email": email,
            "title": _norm_str(canonical.get("title")) or None,
            "managerEmail": _norm_email(canonical.get("manager_email")) or None,
            "dept": _norm_str(canonical.get("dept") or canonical.get("department")) or None,
        })
    return _finalise(members)


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def parse_any(text: str, format_hint: str) -> List[Member]:
    """Dispatch by `format_hint` ('json'|'html'|'csv'). Case-insensitive."""
    fmt = (format_hint or "").strip().lower()
    if fmt == "json":
        return parse_json(text)
    if fmt == "html":
        return parse_html(text)
    if fmt == "csv":
        return parse_csv(text)
    raise OrgChartParseError(f"unsupported format: {format_hint!r}")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _norm_str(v: Any) -> str:
    return v.strip() if isinstance(v, str) else ""


def _norm_email(v: Any) -> str:
    if not isinstance(v, str):
        return ""
    return v.strip().lower()


def _finalise(members: Iterable[Member]) -> List[Member]:
    """Dedupe by email (keep first), cap at MAX_MEMBERS, sanity-check non-empty."""
    seen: Dict[str, Member] = {}
    for m in members:
        email = m.get("email") or ""
        if email and email not in seen:
            seen[email] = m
    if not seen:
        raise OrgChartParseError("no valid members found (need name + email per row)")
    out = list(seen.values())
    if len(out) > MAX_MEMBERS:
        raise OrgChartParseError(
            f"{len(out)} members exceeds limit of {MAX_MEMBERS}"
        )
    return out
