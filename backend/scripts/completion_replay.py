"""Read-only replay of the completion pipeline for "missed_completion" cases.

For each feedback ticket (FB-<n>) or Gmail message id, prints: the commitment, its
source thread, whether the completing email was ingested (emails_processed), the
Ch2/Ch3 hard-gate verdicts (same functions the scanner uses), prior completion
events / classifier invocations, and optionally (--llm) a fresh classifier verdict.

DB reads go ONLY through scripts/harvest/prod_query.py (SELECT-only over ssh, read-only
PGOPTIONS, 4-account allowlist). Default run needs just TOGI_PROD_SSH_TARGET and shows
ticket, commitment, events, classifier invocations and ingestion/timing facts.

Optional, off by default (need server-only secrets): --gmail fetches the message
(recipients/body/labels) and enables the per-gate verdicts; --llm adds one classifier
call (implies --gmail, needs a Gemini key). Both need TOKEN_ENCRYPTION_KEY and
GOOGLE_CLIENT_ID/SECRET in env to decrypt the OAuth tokens read from prod; the token
refresh is in memory only and nothing is written. Gmail calls are GET only.

Run from backend/:
    TOGI_PROD_SSH_TARGET=user@host python -m scripts.completion_replay --ticket 473 477 478 484 553 565
    ... --message-id <gmail id> --user-email jordan.hale@lumen-instruments.example
    ... --gmail [--llm] [--json]
"""
import argparse
import asyncio
import json
import re
import sys
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

_MSG_RE = re.compile(r"via email ([0-9a-zA-Z]+)")


def _step(name: str, ok: Optional[bool], detail: str = "") -> Dict[str, Any]:
    return {"step": name, "ok": ok, "detail": detail}


def evaluate_outbound_gates(
    db, commitment, msg: Dict[str, Any], org_domains: List[str], *, include_internal: bool,
    enabled: bool = True, thread_scoping: bool = True,
) -> List[Dict[str, Any]]:
    """Mirror of scan_outbound_for_completion's pre-LLM filters, per commitment.
    `msg`: id, thread_id, recipients (user excluded), body. Reuses the scanner's own
    helpers so the verdict cannot drift from production. ok=False = candidate dropped."""
    from app.models import ClosureChannel, CommitmentStatus, CounterpartyKind, OutputClass
    from app.services.detection.completion_caller import (
        _is_internal_recipient,
        _same_thread,
        _scope_candidates_by_location,
    )
    from app.services.detection.completion_gate import any_recipient_matches
    from app.services.detection.completion_service import is_artifact_suppressed

    out: List[Dict[str, Any]] = []
    out.append(_step("ENABLE_COMPLETION_DETECTION", enabled))
    recips = msg.get("recipients") or []
    out.append(_step("has_body_and_recipients", bool(msg.get("body")) and bool(recips),
                     f"body_len={len(msg.get('body') or '')} recipients={recips}"))
    external = [r for r in recips if not _is_internal_recipient(r, org_domains)]
    skip_internal = not external and not include_internal
    out.append(_step("not_internal_only_skip", not skip_internal,
                     f"external={external} org_domains={org_domains} include_internal={include_internal}"))
    out.append(_step("open_status", commitment.status in (CommitmentStatus.detected, CommitmentStatus.pending),
                     f"status={getattr(commitment.status, 'value', commitment.status)}"))
    out.append(_step("output_class_user_commitment", commitment.outputClass == OutputClass.user_commitment,
                     f"outputClass={getattr(commitment.outputClass, 'value', commitment.outputClass)}"))
    sentinel = commitment.counterpartyKind == CounterpartyKind.sentinel
    out.append(_step("counterparty_not_sentinel", not sentinel,
                     f"kind={getattr(commitment.counterpartyKind, 'value', commitment.counterpartyKind)} "
                     f"cp={commitment.counterpartyEmailOrDomain!r}"))
    match_recips = recips if include_internal else external
    matched = any_recipient_matches(db, commitment, match_recips)
    out.append(_step("recipient_matches_counterparty", matched is not None,
                     f"matched={matched} cp={commitment.counterpartyEmailOrDomain!r} vs {match_recips}"))
    out.append(_step("not_suppressed",
                     not is_artifact_suppressed(commitment, msg["id"], ClosureChannel.outbound_match)))
    in_thread = _same_thread(commitment.sourceThreadId, msg.get("thread_id"))
    accepted = commitment.acceptedAt is not None
    if thread_scoping:
        kept = bool(_scope_candidates_by_location([(commitment, matched)], msg.get("thread_id")))
    else:
        kept = True
    out.append(_step("thread_acceptance_scope", kept,
                     f"in_thread={in_thread} accepted={accepted} src_thread={commitment.sourceThreadId} "
                     f"msg_thread={msg.get('thread_id')}"))
    return out


def evaluate_inbound_gates(db, commitment, sender: str) -> List[Dict[str, Any]]:
    from app.models import CounterpartyKind
    from app.services.detection.completion_gate import commitment_matches_party
    return [
        _step("counterparty_not_sentinel", commitment.counterpartyKind != CounterpartyKind.sentinel),
        _step("sender_matches_counterparty", commitment_matches_party(db, commitment, sender),
              f"sender={sender} cp={commitment.counterpartyEmailOrDomain!r}"),
    ]


def timing_findings(commitment_created: Optional[datetime], msg_internal: Optional[datetime],
                    processed_at: Optional[datetime]) -> List[Dict[str, Any]]:
    """Order-of-events checks. A sent mail is scanned once (emails_processed dedup); if it
    was processed before the commitment existed it is never re-judged."""
    out = []
    if commitment_created and msg_internal:
        out.append(_step("commitment_created_before_reply", commitment_created <= msg_internal,
                         f"commitment={commitment_created.isoformat()} reply={msg_internal.isoformat()}"))
    if commitment_created and processed_at:
        out.append(_step("reply_processed_after_commitment_existed", processed_at >= commitment_created,
                         f"processed={processed_at.isoformat()} commitment={commitment_created.isoformat()}"))
    return out

def _ser(v):
    return getattr(v, "value", v)


def _ts(v) -> Optional[datetime]:
    if not v:
        return None
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _q(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


class _ProdDB:
    """Minimal stand-in for a Session so the scanner's gate helpers run on prod rows.
    Only the PersonEntity fallback in completion_gate.commitment_matches_party queries;
    entities are preloaded via SELECT and matched on the canonicalEmail it filters on."""

    def __init__(self, entities: Dict[str, Any]):
        self._entities = entities
        self._email = None

    def query(self, *_a):
        return self

    def filter(self, *conds):
        self._email = None
        for c in conds:
            val = getattr(getattr(c, "right", None), "value", None)
            if isinstance(val, str) and "@" in val:
                self._email = val
        return self

    def first(self):
        return self._entities.get(self._email)


def _commitment_from_row(r: Dict[str, Any]):
    from app.models import CommitmentStatus, CounterpartyKind, OutputClass
    def enum(cls, v):
        return cls(v) if v else None
    return SimpleNamespace(
        id=r["id"], userId=r["userId"], title=r.get("title"), description=r.get("description") or "",
        sourceText=r.get("sourceText"), status=enum(CommitmentStatus, r.get("status")),
        outputClass=enum(OutputClass, r.get("outputClass")),
        counterpartyKind=enum(CounterpartyKind, r.get("counterpartyKind")),
        counterpartyName=r.get("counterpartyName"), counterpartyEmailOrDomain=r.get("counterpartyEmailOrDomain"),
        sourceThreadId=r.get("sourceThreadId"), sourceId=r.get("sourceId"), sourceRef=r.get("sourceRef"),
        sourceType=r.get("sourceType"), flags=r.get("flags"), deadlines=r.get("deadlines"),
        acceptedAt=_ts(r.get("acceptedAt")), completedAt=_ts(r.get("completedAt")),
        createdAt=_ts(r.get("createdAt")), closureChannel=r.get("closureChannel"),
        closureArtifactId=r.get("closureArtifactId"), closureSuppressed=r.get("closureSuppressed"),
    )


def _gmail_from_tokens(u: Dict[str, Any]):
    """Optional (--gmail/--llm): needs TOKEN_ENCRYPTION_KEY (server-only) to decrypt the
    OAuth tokens read from prod. Refresh is in memory only; nothing is written anywhere."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    from app.config import settings
    from app.crypto import decrypt_secret
    creds = Credentials(
        token=decrypt_secret(u.get("googleAccessToken")), refresh_token=decrypt_secret(u.get("googleRefreshToken")),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.GOOGLE_CLIENT_ID, client_secret=settings.GOOGLE_CLIENT_SECRET,
    )
    exp = _ts(u.get("googleTokenExpiry"))
    if exp is None or exp < datetime.now(timezone.utc):
        creds.refresh(Request())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _fetch_message(gmail, message_id: str) -> Dict[str, Any]:
    from app.services.gmail.gmail import _extract_all_emails, _extract_email_body
    full = gmail.users().messages().get(userId="me", id=message_id, format="full").execute()
    headers = full.get("payload", {}).get("headers", [])
    def h(n):
        return next((x["value"] for x in headers if x["name"].lower() == n), "")
    ms = full.get("internalDate")
    return {
        "id": message_id, "thread_id": full.get("threadId"), "labels": full.get("labelIds", []),
        "subject": h("subject"), "from": h("from"), "to": h("to"), "cc": h("cc"),
        "all_addrs": _extract_all_emails(headers), "body": _extract_email_body(full),
        "internal": datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc) if ms else None,
    }


def replay_case(select, ticket=None, message_id=None, user_email=None,
                use_gmail=False, run_llm=False, allowed=None) -> Dict[str, Any]:
    """`select(sql) -> list[dict]` is prod_query.run_select (or a fake in tests).

    `allowed`: account emails this run may touch. Checked right after the user
    lookup, before any commitment/email read, Gmail fetch or LLM call."""
    rep: Dict[str, Any] = {}
    fb = None
    if ticket is not None:
        rows = select(f'SELECT * FROM suggestion_feedback WHERE "ticketNumber" = {int(ticket)}')
        if not rows:
            return {"error": f"FB-{ticket} not found"}
        fb = rows[0]
        rep["ticket"] = {"n": fb["ticketNumber"], "type": fb.get("feedbackType"), "category": fb.get("reasonCategory"),
                         "reason": fb.get("reasonText"), "createdAt": fb.get("createdAt")}
        m = _MSG_RE.search(fb.get("reasonText") or "")
        message_id = message_id or (m.group(1) if m else None)
        urows = select(f"SELECT * FROM users WHERE id = {_q(fb['userId'])}")
    else:
        urows = select(f"SELECT * FROM users WHERE email = {_q(user_email)}") if user_email else []
    user = urows[0] if urows else None
    if allowed is not None and (user is None or user["email"] not in allowed):
        label = f"FB-{ticket}" if ticket is not None else (message_id or "case")
        return {"error": f"{label}: user missing or outside the prod allowlist; output withheld"}
    rep["user"] = user["email"] if user else None
    rep["message_id"] = message_id
    uid = user["id"] if user else None

    commitment = None
    if fb and fb.get("commitmentId"):
        crow = select(f"SELECT * FROM commitments WHERE id = {_q(fb['commitmentId'])}")
        if crow:
            commitment = _commitment_from_row(crow[0])
            c = commitment
            rep["commitment"] = {
                "id": c.id, "title": c.title, "status": _ser(c.status), "outputClass": _ser(c.outputClass),
                "createdAt": str(c.createdAt), "acceptedAt": str(c.acceptedAt), "completedAt": str(c.completedAt),
                "closureChannel": c.closureChannel, "closureArtifactId": c.closureArtifactId,
                "counterpartyName": c.counterpartyName, "counterparty": c.counterpartyEmailOrDomain,
                "counterpartyKind": _ser(c.counterpartyKind), "sourceType": c.sourceType, "sourceId": c.sourceId,
                "sourceThreadId": c.sourceThreadId, "sourceRef": c.sourceRef, "flags": c.flags,
                "deadlines": c.deadlines, "closureSuppressed": c.closureSuppressed,
            }
            events = select(
                'SELECT "createdAt", "eventType", actor, payload FROM commitment_event_log '
                f'WHERE "commitmentId" = {_q(c.id)} ORDER BY "createdAt"')
            rep["events"] = [
                {"at": e["createdAt"], "type": e["eventType"], "actor": e["actor"],
                 "payload": {k: v for k, v in (e.get("payload") or {}).items()
                             if k in ("channel", "confidence", "coverage", "artifact_id", "surfaced",
                                      "reasoning", "thread_id")}}
                for e in events if str(e["eventType"]).startswith(("completion", "detected"))]
            rep["classifier_invocations"] = select(
                'SELECT "createdAt", success, "emailProcessedId", left("responseText", 400) AS resp '
                f'FROM model_invocations WHERE "commitmentId" = {_q(c.id)} AND "callSite" = \'detect_completion\' '
                'ORDER BY "createdAt"')
            if c.sourceId:
                src = select(f'SELECT kind, "processedAt" FROM emails_processed WHERE "emailId" = {_q(c.sourceId)}')
                rep["source_email_processed"] = src[0] if src else None

    ep = None
    if message_id:
        eps = select('SELECT kind, "threadId", "processedAt", subject FROM emails_processed '
                     f'WHERE "emailId" = {_q(message_id)}')
        ep = eps[0] if eps else None
        rep["completing_email_processed"] = ep
        rep["completing_email_ingested"] = ep is not None
        if ep and commitment is not None and commitment.sourceThreadId and ep.get("threadId"):
            rep["same_thread_as_source"] = ep["threadId"] == commitment.sourceThreadId

    org_domains = ((user.get("settings") or {}).get("org_domains") or []) if user else []
    if not org_domains and user and "@" in (user.get("email") or ""):
        org_domains = [user["email"].split("@")[1]]
    rep["org_domains"] = org_domains

    from app.config import settings
    if commitment is not None and ep:
        rep["timing_checks"] = timing_findings(commitment.createdAt, None, _ts(ep.get("processedAt")))

    msg = None
    if (use_gmail or run_llm) and user and message_id:
        try:
            msg = _fetch_message(_gmail_from_tokens(user), message_id)
        except Exception as e:  # noqa: BLE001
            rep["gmail_error"] = str(e)[:300]
    if msg:
        sent = "SENT" in msg["labels"]
        me = (user["email"] or "").lower()
        recips = [a for a in msg["all_addrs"] if a != me]
        rep["gmail"] = {"labels": msg["labels"], "thread_id": msg["thread_id"], "from": msg["from"],
                        "to": msg["to"], "cc": msg["cc"], "subject": msg["subject"],
                        "internalDate": str(msg["internal"]), "body_len": len(msg["body"]),
                        "body_head": msg["body"][:300], "direction": "sent" if sent else "inbound"}
        if commitment is not None:
            ents: Dict[str, Any] = {}
            addrs = {a.lower() for a in recips}
            sender = (re.search(r"<([^>]+)>", msg["from"]) or [None, msg["from"]])[1].strip().lower()
            addrs.add(sender)
            emails = ", ".join(_q(a) for a in sorted(addrs))
            for e in select('SELECT "canonicalEmail", identities FROM person_entities '
                            f'WHERE "userId" = {_q(uid)} AND "canonicalEmail" IN ({emails})'):
                ents[e["canonicalEmail"]] = SimpleNamespace(**e)
            db = _ProdDB(ents)
            checks = timing_findings(commitment.createdAt, msg["internal"],
                                     _ts(ep.get("processedAt")) if ep else None)
            if sent:
                checks += evaluate_outbound_gates(
                    db, commitment, {"id": message_id, "thread_id": msg["thread_id"], "recipients": recips,
                                     "body": msg["body"]}, org_domains,
                    include_internal=settings.COMPLETION_CH2_INCLUDE_INTERNAL,
                    enabled=settings.ENABLE_COMPLETION_DETECTION,
                    thread_scoping=settings.ENABLE_COMPLETION_THREAD_SCOPING)
            else:
                checks += evaluate_inbound_gates(db, commitment, sender)
            rep["gate_checks"] = checks
            rep["first_failed_gate"] = next((c_["step"] for c_ in checks if c_["ok"] is False), None)
            if run_llm:
                from app.services.detection.completion_detector import detect_completion
                from app.services.detection.completion_service import threshold_for
                c = commitment
                res = asyncio.run(detect_completion(
                    commitment_title=c.title or c.description[:80], commitment_description=c.description,
                    commitment_source_text=c.sourceText, commitment_deadlines=c.deadlines,
                    commitment_counterparty_name=c.counterpartyName,
                    commitment_counterparty_id=c.counterpartyEmailOrDomain,
                    commitment_is_vague="is_vague" in (c.flags or []), email_subject=msg["subject"],
                    email_from=msg["from"], email_to=msg["to"], email_body=msg["body"], prior_turn=None,
                    channel="outbound_match" if sent else "inbound_implicit", capture=None))
                rep["llm"] = {"match_confidence": res.match_confidence, "coverage": res.coverage,
                              "reasoning": res.reasoning, "high": threshold_for(c, level="high"),
                              "medium": threshold_for(c, level="medium"),
                              "note": "prior_turn omitted; tiebreak/out-of-thread strictness not applied"}
    elif commitment is not None and "gmail_error" not in rep:
        rep["note"] = ("DB-only run: per-gate verdicts need the message's recipients/body; "
                       "re-run with --gmail (needs TOKEN_ENCRYPTION_KEY) for them.")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticket", type=int, nargs="*", default=[], help="FB ticket numbers")
    ap.add_argument("--message-id", nargs="*", default=[], help="Gmail message ids (needs --user-email)")
    ap.add_argument("--user-email")
    ap.add_argument("--gmail", action="store_true", help="fetch the message from Gmail (needs TOKEN_ENCRYPTION_KEY)")
    ap.add_argument("--llm", action="store_true", help="also call the classifier (implies --gmail; uncaptured)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.ticket and not args.message_id:
        ap.error("give --ticket and/or --message-id")

    from scripts.harvest.prod_query import AUTHORIZED_ACCOUNTS, run_select
    if args.message_id and not args.user_email:
        ap.error("--message-id needs --user-email")
    if args.user_email and args.user_email not in AUTHORIZED_ACCOUNTS:
        ap.error(f"{args.user_email} not in the prod allowlist")

    results = []
    for t in args.ticket:
        results.append(replay_case(run_select, ticket=t, use_gmail=args.gmail, run_llm=args.llm,
                                   allowed=AUTHORIZED_ACCOUNTS))
    for mid in args.message_id:
        results.append(replay_case(run_select, message_id=mid, user_email=args.user_email,
                                   use_gmail=args.gmail, run_llm=args.llm, allowed=AUTHORIZED_ACCOUNTS))

    if args.json:
        print(json.dumps(results, indent=2, default=str))
    else:
        for r in results:
            print("=" * 78)
            for k, v in r.items():
                if k == "gate_checks":
                    print("gate_checks:")
                    for c_ in v:
                        mark = {True: "PASS", False: "FAIL", None: "  - "}[c_["ok"]]
                        print(f"  [{mark}] {c_['step']}  {c_['detail']}")
                else:
                    print(f"{k}: {json.dumps(v, default=str)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
