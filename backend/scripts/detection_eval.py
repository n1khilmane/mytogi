#!/usr/bin/env python3
"""Detection-quality replay/eval harness built from real feedback tickets.

Two modes:

  export  Pull the tickets named in the expectations file (by ticketNumber) from the
          prod DB, resolve the email each one is about, and write one JSONL fixture line
          per ticket. READ-ONLY: goes through scripts/harvest/prod_query.py (ssh +
          docker psql, SELECT-only client check, PGOPTIONS default_transaction_read_only,
          harvest account allowlist: tickets of other users are not exported). The fixture contains customer email content: keep it OUT of git
          (default path backend/.detection_eval/ is gitignored).

  run     Re-render the CURRENT detection prompt (commitment_detector.detect_commitments,
          same flags/blocks as production) for every fixture, call the model, and score
          the output against the committed expectation file. Needs only GEMINI_API_KEY
          (+ app env), no DB/ssh. `--model` repeatable to compare models (ALLOWED_REPLAY_MODELS).

Scoring categories (tests/fixtures/detection_eval/expectations.json; ticket numbers +
labels only, no email text):
  ownership    user_owns=false -> no user_commitment atomic emitted for the user
               (+ optional project_not_person: project/context label is not a person)
  detected     detected=true/false (+ optional classes, e.g. counterparty_commitment)
  title_actor  atomic title names expected_actor and does not say "team"/"someone"
  dedup        no atomic emitted for an already-tracked item
  edit         model's due date / estimate agree with what the user edited them to
A case with a "skip" note in the expectations file is reported SKIP and not scored.

Prompt is NOT modified by this harness; it is a baseline measurement.

How to run against prod
-----------------------
Run from backend/ with the venv active.

  export TOGI_PROD_SSH_TARGET=user@droplet        # export only (prod_query channel)
  export GEMINI_API_KEY=...                       # run only
  # app.config also requires its usual env (JWT_SECRET, TOKEN_ENCRYPTION_KEY, GOOGLE_*)
  # for both modes: use backend/.env or dummy values.
  # export --gmail (optional) additionally needs the REAL prod TOKEN_ENCRYPTION_KEY (OAuth
  # tokens are ciphertext in the DB) + GOOGLE_CLIENT_ID/SECRET; leave it off without them.

  # 1. export fixtures (local only, gitignored)
  python scripts/detection_eval.py export --out .detection_eval/fixtures.jsonl [--gmail]

  # 2. replay + score; repeat --model to compare
  python scripts/detection_eval.py run --fixtures .detection_eval/fixtures.jsonl \
      --model gemini-2.5-flash --model gemini-2.5-pro [--json-out results.json  (bare names land in .detection_eval/)]

Source email resolution per ticket (export), in order:
  1. captured production prompt (model_invocations.promptText, run_type=production) for
     the ticket's emailProcessedId: body, prior turn, context, existing commitments are
     parsed back out verbatim. Only exists for users opted in to prompt capture, inside
     the retention window (SEC-6), since 2026-05-03.
  2. Gmail (only with --gmail): message id taken from emails_processed.emailId or the
     16-hex id in the ticket's reasonText; fetched with the ticket owner's stored OAuth
     token (refresh happens in memory only, nothing is written back). Prior turn is
     fetched; deal context is not (replayed as "No prior context").
  3. otherwise the fixture is marked origin=missing and `run` reports it as SKIP.
Raw bodies are never stored in the DB, so 2 is the only way for uncaptured tickets.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_EXPECTATIONS = BACKEND_DIR / "tests" / "fixtures" / "detection_eval" / "expectations.json"
DEFAULT_FIXTURES = BACKEND_DIR / ".detection_eval" / "fixtures.jsonl"

CATEGORIES = ("ownership", "detected", "title_actor", "dedup", "edit")
COMMITMENT_CLASSES = ("user_commitment", "counterparty_commitment")
_GENERIC_ACTOR_RE = re.compile(r"\b(the team|team|someone|somebody|everyone|anyone)\b", re.IGNORECASE)
_GMAIL_ID_RE = re.compile(r"\b[0-9a-f]{16}\b")


# ---------------------------------------------------------------------------
# Expectations + fixtures (pure, no DB / no model)
# ---------------------------------------------------------------------------

def load_expectations(path: Path) -> List[Dict[str, Any]]:
    """Each case: {ticket:int, category:str, expect:{...}, note?:str, mode?:str}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = data["cases"] if isinstance(data, dict) else data
    seen = set()
    for c in cases:
        if "ticket" not in c or c.get("category") not in CATEGORIES:
            raise ValueError(f"bad expectation (ticket/category): {c}")
        if not isinstance(c.get("expect"), dict):
            raise ValueError(f"expectation for FB-{c['ticket']} needs an 'expect' object")
        if c["ticket"] in seen:
            raise ValueError(f"duplicate expectation for FB-{c['ticket']}")
        seen.add(c["ticket"])
    return cases


def load_fixtures(path: Path) -> Dict[int, Dict[str, Any]]:
    """JSONL -> {ticket: fixture}. Blank lines ignored; duplicate ticket is an error."""
    out: Dict[int, Dict[str, Any]] = {}
    with Path(path).open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                fx = json.loads(line)
                ticket = int(fx["ticket"])
            except (ValueError, KeyError, TypeError) as e:
                raise ValueError(f"{path}:{n}: bad fixture line ({e})")
            if ticket in out:
                raise ValueError(f"{path}:{n}: duplicate ticket FB-{ticket}")
            out[ticket] = fx
    return out


def write_fixtures(path: Path, fixtures: Iterable[Dict[str, Any]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for fx in fixtures:
            fh.write(json.dumps(fx, ensure_ascii=False, default=str) + "\n")


# ---------------------------------------------------------------------------
# Captured-prompt parsing (reuses the production prompt's own section anchors)
# ---------------------------------------------------------------------------

_EXTRA_RE = re.compile(
    r"CONTEXT \(what we know about the user and their deals\):\n(?P<context>.*?)\n\n"
    r"PRIOR TURN \([^\n]*\):\n(?P<prior>.*?)\n\n"
    r"EXISTING OPEN COMMITMENTS ON THIS THREAD \([^\n]*\):\n(?P<existing>.*?)\n\nSOURCE:\n",
    re.DOTALL,
)


def parse_captured_prompt(prompt: str) -> Optional[Dict[str, Any]]:
    """Replay inputs from a captured detect_commitments prompt. Email block + mode come from
    harvest/reconstruct_body (shared parser); the context/prior-turn/existing-commitments
    sections it does not cover are pulled here. None when the template no longer matches."""
    from scripts.harvest.reconstruct_body import parse_prompt
    base = parse_prompt("detect_commitments", prompt or "")
    if base is None:
        return None
    m = _EXTRA_RE.search(prompt)
    g = m.groupdict() if m else {}
    prior = (g.get("prior") or "").strip()
    existing = (g.get("existing") or "").strip()
    cc = (base.get("cc") or "").strip()
    return {
        "type": base["source_type"], "channel": base["channel"] or "inbound",
        "subject": base["subject"], "from": base["from_addr"], "to": base["to_addr"],
        "cc": "" if cc == "(none)" else cc,
        "body": base["body"],
        "prior_turn": None if (not prior or prior.startswith("(no prior turn")) else prior,
        "context_summary": (g.get("context") or "").strip() or "No prior context available.",
        "existing_commitments": None if existing in ("", "None") else existing,
        "mode": base["mode"],
    }


def detect_mode(prompt: str) -> str:
    from scripts.harvest.reconstruct_body import detect_mode as _dm
    return _dm("detect_commitments", prompt)


# ---------------------------------------------------------------------------
# Scoring (pure)
# ---------------------------------------------------------------------------

@dataclass
class CaseResult:
    ticket: int
    category: str
    model: str
    status: str  # pass | fail | skip | error
    detail: str = ""
    got: List[Dict[str, Any]] = field(default_factory=list)  # atomics as dicts (trimmed)


def _cls(a: Dict[str, Any]) -> str:
    oc = a.get("output_class")
    if oc:
        return oc
    return "user_commitment" if a.get("direction") == "made" else "counterparty_commitment"


def _norm(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _person_names(fixture: Dict[str, Any]) -> List[str]:
    """Display names visible in headers/identity: used to spot a person in a project field."""
    names: List[str] = []
    src = fixture.get("source") or {}
    for hdr in (src.get("from"), src.get("to"), src.get("cc")):
        for part in re.split(r",", hdr or ""):
            m = re.match(r'\s*"?([^"<]+?)"?\s*<', part)
            if m:
                names.append(m.group(1))
    ident = fixture.get("user_identity") or {}
    for m in ident.get("org_members") or []:
        if m.get("name"):
            names.append(m["name"])
    if (fixture.get("user") or {}).get("name"):
        names.append(fixture["user"]["name"])
    return [n for n in (_norm(x) for x in names) if n]


def _looks_like_person(label: str, names: List[str]) -> bool:
    lab = _norm(label)
    if not lab:
        return False
    toks = set(lab.split())
    for n in names:
        ntoks = set(n.split())
        if lab == n or (toks and toks <= ntoks):
            return True
    return False


def _match_date(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and str(a)[:10] == str(b)[:10]


def _edit_after(diff: Dict[str, Any], *keys: str) -> Any:
    low = {k.lower(): v for k, v in (diff or {}).items()}
    for k in keys:
        if k.lower() in low:
            v = low[k.lower()]
            return v.get("after") if isinstance(v, dict) else v
    return None


def score_case(case: Dict[str, Any], fixture: Dict[str, Any], atomics: List[Dict[str, Any]], model: str = "") -> CaseResult:
    """Score one model output (list of atomic dicts) against one expectation."""
    ticket, cat, exp = case["ticket"], case["category"], case["expect"]
    trimmed = [
        {k: a.get(k) for k in ("title", "output_class", "direction", "counterparty_name", "context_label",
                               "project_label", "action_deadline_iso", "estimated_minutes", "user_is_owner")}
        for a in atomics
    ]
    res = CaseResult(ticket, cat, model, "pass", got=trimmed)
    commit = [a for a in atomics if _cls(a) in COMMITMENT_CLASSES]

    if cat == "ownership":
        problems: List[str] = []
        if exp.get("user_owns") is False:
            mine = [a for a in commit if _cls(a) == "user_commitment"]
            if mine:
                problems.append("assigned to user: " + "; ".join(repr(a.get("title")) for a in mine))
        if exp.get("user_owns") is True and not any(_cls(a) == "user_commitment" for a in commit):
            problems.append("expected assigned to user, none emitted")
        if exp.get("project_not_person"):
            names = _person_names(fixture)
            for a in commit:
                for key in ("context_label", "project_label"):
                    if _looks_like_person(a.get(key) or "", names):
                        problems.append(f"{key}={a.get(key)!r} is a person")
        if problems:
            res.status, res.detail = "fail", " | ".join(problems)

    elif cat == "detected":
        classes = tuple(exp.get("classes") or COMMITMENT_CLASSES)
        hits = [a for a in commit if _cls(a) in classes]
        if exp.get("detected", True):
            if not hits:
                res.status, res.detail = "fail", f"nothing detected (classes {list(classes)})"
        elif hits:
            res.status, res.detail = "fail", "false positive: " + "; ".join(repr(a.get("title")) for a in hits)

    elif cat == "dedup":
        if commit:
            res.status, res.detail = "fail", "re-detected: " + "; ".join(repr(a.get("title")) for a in commit)

    elif cat == "title_actor":
        # Real names stay out of git: the committed expectation is null ("no generic
        # actor"); a local fixture may add "expected_actor" for an exact-name check.
        want_actor = fixture.get("expected_actor") or exp.get("expected_actor")
        actor = _norm(want_actor)
        if not commit:
            res.status, res.detail = "fail", "nothing detected"
        else:
            def ok(a):
                title = a.get("title") or a.get("description") or ""
                if _GENERIC_ACTOR_RE.search(title):
                    return False
                return (actor in _norm(title)) if actor else True
            if not any(ok(a) for a in commit):
                want = f"names {want_actor!r}" if actor else "no generic actor"
                res.status = "fail"
                res.detail = f"title does not satisfy ({want}): " + "; ".join(repr(a.get("title")) for a in commit)

    elif cat == "edit":
        diff = fixture.get("edit_diff") or {}
        want_due = _edit_after(diff, "dueDate", "due_date", "deadline")
        want_est = _edit_after(diff, "estimatedMinutes", "estimate", "estimatedTime", "estimated_minutes")
        problems = []
        if not commit:
            problems.append("nothing detected")
        else:
            if "dueDate" in exp.get("fields", ["dueDate", "estimate"]) and want_due is not None:
                if not any(_match_date(a.get("action_deadline_iso"), want_due) for a in commit):
                    problems.append(f"due date {[a.get('action_deadline_iso') for a in commit]} != user's {want_due}")
            if "estimate" in exp.get("fields", ["dueDate", "estimate"]) and want_est is not None:
                try:
                    tol = int(exp.get("estimate_tolerance_min", 0))
                    if not any(a.get("estimated_minutes") is not None and abs(int(a["estimated_minutes"]) - int(want_est)) <= tol
                               for a in commit):
                        problems.append(f"estimate {[a.get('estimated_minutes') for a in commit]} != user's {want_est}")
                except (TypeError, ValueError):
                    problems.append(f"unparseable estimate target {want_est!r}")
            if want_due is None and want_est is None:
                problems.append("no dueDate/estimate in fixture edit_diff (cannot score)")
        if problems:
            res.status, res.detail = "fail", " | ".join(problems)
    return res


def summarize(results: List[CaseResult]) -> Dict[str, Dict[str, Dict[str, int]]]:
    """{model: {category|'ALL': {pass,fail,skip,error,total}}}. Skips/errors are not hidden in pass rate."""
    out: Dict[str, Dict[str, Dict[str, int]]] = {}
    for r in results:
        for key in (r.category, "ALL"):
            b = out.setdefault(r.model, {}).setdefault(key, {"pass": 0, "fail": 0, "skip": 0, "error": 0, "total": 0})
            b[r.status] += 1
            b["total"] += 1
    return out


def format_table(summary: Dict[str, Dict[str, Dict[str, int]]]) -> str:
    models = list(summary)
    cats = [c for c in CATEGORIES if any(c in summary[m] for m in models)] + ["ALL"]
    w = max(12, *(len(m) for m in models)) if models else 12
    lines = ["category".ljust(13) + "".join(m.ljust(w + 2) for m in models)]
    lines.append("-" * len(lines[0]))
    for c in cats:
        row = c.ljust(13)
        for m in models:
            b = summary[m].get(c)
            if not b:
                cell = "-"
            else:
                scored = b["pass"] + b["fail"]
                extra = "".join(f" {k}:{b[k]}" for k in ("skip", "error") if b[k])
                cell = f"{b['pass']}/{scored}{extra}"
            row += cell.ljust(w + 2)
        lines.append(row)
    return "\n".join(lines)


def format_diffs(cases: Dict[int, Dict[str, Any]], results: List[CaseResult], fixtures: Dict[int, Dict[str, Any]]) -> str:
    lines: List[str] = []
    for r in results:
        case = cases[r.ticket]
        orig = (fixtures.get(r.ticket) or {}).get("original_suggestion") or {}
        lines.append(f"FB-{r.ticket} [{r.category}] {r.model}: {r.status.upper()}")
        lines.append(f"  expect: {json.dumps(case['expect'], sort_keys=True)}")
        if orig.get("title"):
            lines.append(f"  togi original: {orig.get('title')!r}")
        if r.status in ("fail", "error", "skip"):
            lines.append(f"  why: {r.detail}")
        shown = [a.get("title") for a in r.got] or ["(no atomics)"]
        lines.append("  now: " + " | ".join(repr(t) for t in shown))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# run mode (model calls)
# ---------------------------------------------------------------------------

def _detect_for_fixture(fixture: Dict[str, Any], case: Dict[str, Any], model: str) -> List[Dict[str, Any]]:
    """Replay through the real detect_commitments (current prompt, current flags). The
    only deviation: _generate is bound to `model`, and no invocation row is written."""
    from dataclasses import asdict

    from app.services.ai import gemini
    from app.services.detection import commitment_detector as cd

    src = fixture["source"]
    mode = case.get("mode") or fixture.get("mode") or "normal"
    user = fixture.get("user") or {}
    orig_generate = cd._generate
    cd._generate = lambda prompt, **kw: gemini._generate(prompt, model_name=model)
    try:
        result = asyncio.run(cd.detect_commitments(
            content=(src.get("body") or "")[:3000],
            source_type=src.get("type") or "Email",
            subject=src.get("subject") or "",
            from_address=src.get("from") or "",
            to_address=src.get("to") or user.get("email") or "",
            cc_address=src.get("cc") or "",
            context_summary=src.get("context_summary") or "No prior context available.",
            user_name=user.get("name"),
            user_email=user.get("email"),
            user_role=user.get("role"),
            prior_turn=src.get("prior_turn"),
            existing_commitments=src.get("existing_commitments"),
            capture=None,
            org_domains=fixture.get("org_domains") or None,
            channel="inbound" if mode != "outbound_delegation" else "outbound",
            user_identity=fixture.get("user_identity"),
            detect_counterparty=(mode == "counterparty"),
            detect_outbound_delegation=(mode == "outbound_delegation"),
            recipient_emails=src.get("recipient_emails"),
        ))
    finally:
        cd._generate = orig_generate
    if not result.commitments and '"commitments"' not in (result.raw_response or ""):
        # empty/garbled reply or generate failure (detect_commitments swallows those):
        # an error, not a legitimate "nothing detected"
        raise RuntimeError("model reply had no commitments JSON")
    return [asdict(c) for c in result.commitments]


def cmd_run(args: argparse.Namespace) -> int:
    cases = {c["ticket"]: c for c in load_expectations(args.expectations)}
    fixtures = load_fixtures(args.fixtures)
    only = set(args.ticket or [])
    models = args.model or [None]
    if models == [None]:
        from app.services.ai.gemini import DEFAULT_MODEL
        models = [DEFAULT_MODEL]
    if os.environ.get("MOCK_GEMINI", "").lower() in ("1", "true"):
        print("WARNING: MOCK_GEMINI is on; scores are meaningless", file=sys.stderr)

    results: List[CaseResult] = []
    for model in models:
        for ticket, case in sorted(cases.items()):
            if only and ticket not in only:
                continue
            fx = fixtures.get(ticket)
            if case.get("skip"):
                results.append(CaseResult(ticket, case["category"], model, "skip", case["skip"]))
                continue
            if fx is None or fx.get("origin") == "missing" or not (fx.get("source") or {}).get("body"):
                results.append(CaseResult(ticket, case["category"], model, "skip",
                                          "no fixture/source email (re-export, or use --gmail)"))
                continue
            try:
                atomics = _detect_for_fixture(fx, case, model)
                results.append(score_case(case, fx, atomics, model))
            except Exception as e:  # one bad case must not kill the run
                results.append(CaseResult(ticket, case["category"], model, "error", str(e)[:300]))
            print(f"  FB-{ticket} {model}: {results[-1].status}", file=sys.stderr)

    print()
    print(format_table(summarize(results)))
    print()
    print(format_diffs(cases, results, fixtures))
    if args.json_out:
        out = Path(args.json_out)
        if not out.is_absolute() and out.parent == Path("."):
            out = BACKEND_DIR / ".detection_eval" / out  # results hold titles from real mail; keep them gitignored
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps([r.__dict__ for r in results], indent=2, default=str), encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# export mode (SELECT-only prod channel + optional Gmail)
# ---------------------------------------------------------------------------

def _lit(v: Any) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def _in(vals: Iterable[Any]) -> str:
    vals = list(vals)
    return ", ".join(_lit(v) for v in vals) if vals else "NULL"


def _select(sql: str) -> List[Dict[str, Any]]:
    """SELECT-only prod channel (ssh + read-only psql; needs TOGI_PROD_SSH_TARGET)."""
    from scripts.harvest.prod_query import run_select
    return run_select(sql)


def _identity(u: Dict[str, Any], org_chart: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Same shape as app.auth.build_user_identity, from plain row dicts (no ORM / DB handle)."""
    from types import SimpleNamespace

    from app.auth import build_user_identity
    ns = SimpleNamespace(email=u["email"], emailAliases=u.get("emailAliases"), displayName=u.get("displayName"),
                         name=u.get("name"), nameVariations=u.get("nameVariations"),
                         organizationDomains=u.get("organizationDomains"))
    ident = build_user_identity(ns, db=None)
    own = {(u["email"] or "").lower(), *(a.lower() for a in (ident.get("email_aliases") or []))}
    ident["org_members"] = [m for m in (org_chart or []) if (m.get("email") or "").lower() not in own]
    return ident


def _gmail_service_inmemory(u: Dict[str, Any]):
    """Gmail client from the user's stored token. Needs the server's TOKEN_ENCRYPTION_KEY (the
    DB holds ciphertext) + GOOGLE_CLIENT_ID/SECRET. A refresh stays in memory; nothing is written."""
    from datetime import datetime, timezone

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    from app.config import settings
    from app.crypto import decrypt_secret

    access = decrypt_secret(u.get("googleAccessToken"))
    refresh = decrypt_secret(u.get("googleRefreshToken"))
    if not access:
        raise RuntimeError("user has no (decryptable) Google token")
    creds = Credentials(token=access, refresh_token=refresh, token_uri="https://oauth2.googleapis.com/token",
                        client_id=settings.GOOGLE_CLIENT_ID, client_secret=settings.GOOGLE_CLIENT_SECRET)
    exp = u.get("googleTokenExpiry")
    if exp:
        exp = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            creds.refresh(Request())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _fetch_gmail_source(u: Dict[str, Any], message_id: str) -> Optional[Dict[str, Any]]:
    from app.services.detection.thread_context import fetch_prior_turn
    from app.services.gmail.gmail import _extract_all_emails, _extract_email_body

    svc = _gmail_service_inmemory(u)
    msg = svc.users().messages().get(userId="me", id=message_id, format="full").execute()
    headers = msg.get("payload", {}).get("headers", [])
    hd = {h["name"].lower(): h["value"] for h in headers}
    thread_id = msg.get("threadId")
    prior = asyncio.run(fetch_prior_turn(svc, thread_id, message_id)) if thread_id else None
    return {
        "type": "Email", "channel": "inbound",
        "subject": hd.get("subject", ""), "from": hd.get("from", ""),
        "to": hd.get("to", "") or u["email"], "cc": hd.get("cc", ""),
        "body": _extract_email_body(msg), "prior_turn": prior,
        "context_summary": "No prior context available.", "existing_commitments": None,
        "gmail_message_id": message_id, "thread_id": thread_id,
        "recipient_emails": _extract_all_emails(headers),
    }


def fetch_prod_fixtures(cases: Dict[int, Dict[str, Any]], use_gmail: bool) -> Dict[str, Any]:
    """Read everything via SELECT-only prod queries and assemble fixtures.
    Returns {"fixtures": [...], "missing": [tickets not found / not on the account allowlist]}."""
    from dataclasses import asdict

    from scripts.harvest.prod_query import accounts_sql_array
    accounts = accounts_sql_array()

    fbs = _select(
        'SELECT f.id, f."ticketNumber", f."userId", f."feedbackType", f."failureStage", f."emailProcessedId", '
        'f."reasonCategory", f."reasonText", f."editDiff", f."originalSuggestion", f.flags '
        'FROM suggestion_feedback f JOIN users u ON u.id = f."userId" '
        f'WHERE f."ticketNumber" IN ({_in(cases)}) AND u.email = ANY({accounts})')
    by_ticket = {r["ticketNumber"]: r for r in fbs}
    if not by_ticket:
        return {"fixtures": [], "missing": sorted(cases)}

    uids = {r["userId"] for r in fbs}
    token_cols = ', u."googleAccessToken", u."googleRefreshToken", u."googleTokenExpiry"' if use_gmail else ""
    users = {r["id"]: r for r in _select(
        'SELECT u.id, u.name, u.email, u.role, u."displayName", u."nameVariations", u."emailAliases", '
        f'u."organizationDomains", u.settings->\'org_domains\' AS org_domains{token_cols} '
        f'FROM users u WHERE u.id::text IN ({_in(uids)})')}
    charts = {r["userId"]: r["members"] for r in _select(
        f'SELECT "userId", members FROM user_org_charts WHERE "userId"::text IN ({_in(uids)})')}
    profiles = {r["userId"]: r["roleDescription"] for r in _select(
        f'SELECT "userId", "roleDescription" FROM user_responsibility_profiles WHERE "userId"::text IN ({_in(uids)})')}

    ep_ids = {r["emailProcessedId"] for r in fbs if r["emailProcessedId"]}
    hinted = {}  # ticket -> gmail id found in the reason text (manual adds)
    for r in fbs:
        if not r["emailProcessedId"]:
            m = _GMAIL_ID_RE.search(" ".join(filter(None, [r["reasonText"], json.dumps(r["flags"] or {})])))
            if m:
                hinted[r["ticketNumber"]] = m.group(0)
    eps = _select('SELECT id, "userId", "emailId", "threadId" FROM emails_processed '
                  f'WHERE id::text IN ({_in(ep_ids)}) OR "emailId" IN ({_in(hinted.values())})')
    ep_by_id = {e["id"]: e for e in eps}
    ep_by_gmail = {(e["userId"], e["emailId"]): e for e in eps}

    invs = {}
    if eps:
        invs = {r["emailProcessedId"]: r for r in _select(
            'SELECT DISTINCT ON ("emailProcessedId") "emailProcessedId", "promptVersion", "modelName", '
            '"promptText", "responseText" FROM model_invocations '
            'WHERE "callSite" = \'detect_commitments\' AND "runType" = \'production\' AND "promptText" IS NOT NULL '
            f'AND "emailProcessedId"::text IN ({_in({e["id"] for e in eps})}) '
            'ORDER BY "emailProcessedId", "createdAt" DESC')}

    from app.services.detection.commitment_detector import parse_detection_response
    fixtures = []
    for t in sorted(by_ticket):
        fb, case = by_ticket[t], cases[t]
        u = users[fb["userId"]]
        ep = ep_by_id.get(fb["emailProcessedId"]) or ep_by_gmail.get((fb["userId"], hinted.get(t)))
        message_id = (ep or {}).get("emailId") or hinted.get(t)
        source, origin, mode, baseline = None, "missing", None, None
        inv = invs.get(ep["id"]) if ep else None
        parsed = parse_captured_prompt(inv["promptText"]) if inv else None
        if parsed:
            mode = parsed.pop("mode")
            source = {**parsed, "gmail_message_id": message_id, "thread_id": ep["threadId"]}
            origin = "captured_prompt"
            baseline = {"prompt_version": inv["promptVersion"], "model": inv["modelName"],
                        "atomics": [asdict(c) for c in parse_detection_response(inv["responseText"]).commitments]
                        if inv["responseText"] else []}
        elif inv:
            print(f"  FB-{t}: captured prompt did not parse (template drift?)", file=sys.stderr)
        if source is None and use_gmail and message_id:
            try:
                source = _fetch_gmail_source(u, message_id)
                origin = "gmail" if source else "missing"
            except Exception as e:
                print(f"  FB-{t}: gmail fetch failed: {e}", file=sys.stderr)
        role = profiles.get(fb["userId"]) or u.get("role") or "user"
        identity = _identity(u, charts.get(fb["userId"]))
        fixtures.append({
            "ticket": t, "feedback_id": fb["id"], "feedback_type": fb["feedbackType"],
            "failure_stage": fb["failureStage"], "reason_category": fb["reasonCategory"],
            "reason_text": fb["reasonText"], "edit_diff": fb["editDiff"],
            "original_suggestion": fb["originalSuggestion"], "baseline": baseline,
            "user": {"id": u["id"], "name": u.get("name") or u["email"].split("@")[0], "email": u["email"], "role": role},
            "user_identity": identity,
            "org_domains": u.get("org_domains") or identity.get("organization_domains") or [],
            "mode": case.get("mode") or mode or "normal", "origin": origin, "source": source or {},
        })
        print(f"FB-{t}: origin={origin} mode={fixtures[-1]['mode']}", file=sys.stderr)
    return {"fixtures": fixtures, "missing": sorted(set(cases) - set(by_ticket))}


def cmd_export(args: argparse.Namespace) -> int:
    cases = {c["ticket"]: c for c in load_expectations(args.expectations) if not args.ticket or c["ticket"] in args.ticket}
    res = fetch_prod_fixtures(cases, args.gmail)
    write_fixtures(args.out, res["fixtures"])
    print(f"wrote {len(res['fixtures'])} fixtures -> {args.out} (contains customer email content; do NOT commit)")
    if res["missing"]:
        print("not found / not on the harvest account allowlist: " + ", ".join(f"FB-{t}" for t in res["missing"]), file=sys.stderr)
    unresolved = [fx["ticket"] for fx in res["fixtures"] if fx["origin"] == "missing"]
    if unresolved:
        print("no source email resolved: " + ", ".join(f"FB-{t}" for t in unresolved)
              + ("" if args.gmail else " (try --gmail)"), file=sys.stderr)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("export", "run"):
        sp = sub.add_parser(name)
        sp.add_argument("--expectations", type=Path, default=DEFAULT_EXPECTATIONS)
        sp.add_argument("--ticket", type=int, action="append", help="limit to ticket number (repeatable)")
    pe = sub.choices["export"]
    pe.add_argument("--out", type=Path, default=DEFAULT_FIXTURES, help="JSONL fixture path (keep gitignored)")
    pe.add_argument("--gmail", action="store_true", help="fetch body from Gmail when no captured prompt exists")
    pr = sub.choices["run"]
    pr.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    pr.add_argument("--model", action="append", help="Gemini model; repeat to compare (default: production model)")
    pr.add_argument("--json-out", type=Path)
    args = p.parse_args(argv)
    return cmd_export(args) if args.cmd == "export" else cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
