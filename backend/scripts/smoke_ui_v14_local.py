"""Hit every endpoint the v14 sidebar / panel calls and print what the UI will read.

    python scripts/smoke_ui_v14_local.py --token <jwt> [--base http://127.0.0.1:3001]
        [--message <hex> --thread <hex>]

Read-only except nothing: no mutations. Exit code 1 if a required endpoint fails or
a required field is missing, so it doubles as a contract check against a deployed
backend (flags on). Against a backend with ENABLE_UI_V14 off, the rollout-06 routes
must 404 and the display fields must be null — pass --flag-off to assert that instead.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

REQUIRED_CARD_FIELDS = (
    "id", "title", "description", "status", "outputClass", "acceptedAt", "completedAt",
    "suggestedDueDate", "estimatedMinutes", "sourceId", "sourceThreadId", "sourceRef",
    "primaryContextId", "contextName", "taskId", "agendaOrder", "closureChannel",
    "closureArtifactId", "closureThreadId", "counterpartyName", "counterpartyEmailOrDomain",
)
V14_FIELDS = ("holder", "owner", "area", "projectDueDate", "nextFollowUpAt", "closureReason",
              "subtaskCount", "subtasks", "sourceThreadMessageCount")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:3001")
    ap.add_argument("--message", default="e2e00000000a0001")
    ap.add_argument("--thread", default="e2e00000000a0000")
    ap.add_argument("--flag-off", action="store_true", help="assert the ENABLE_UI_V14=off contract")
    a = ap.parse_args()
    fails: list[str] = []

    def get(path):
        req = urllib.request.Request(a.base + path, headers={"Authorization": f"Bearer {a.token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, e.read()[:200].decode(errors="replace")

    def need(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    s, me = get("/api/auth/me")
    print("auth/me", s)
    need(s == 200 and me.get("email"), "token resolves to a user")
    s, ident = get("/api/profile/identity")
    need(s == 200 and "primaryEmail" in ident, "profile/identity (who-strip avatar)")
    s, ctx = get("/api/contexts/")
    need(s == 200, f"contexts list ({len(ctx) if s == 200 else ctx})")
    if s == 200 and not a.flag_off:
        need(all("dueDate" in c for c in ctx), "contexts carry dueDate (proj. cell)")
    s, org = get("/api/orgchart")
    need(s in (200, 404), f"orgchart {s} (404 = none uploaded, UI treats as [])")

    s, ds = get(f"/api/gmail/detection-status?messageId={a.message}&threadId={a.thread}")
    if a.flag_off:
        need(s == 404, "detection-status 404 while ENABLE_DETECTION_STATUS off")
    else:
        need(s == 200 and ds.get("status") in ("running", "idle"), f"detection-status → {ds if s == 200 else s}")

    s, tc = get(f"/api/gmail/thread-context?messageId={a.message}&threadId={a.thread}&includeCounterparty=true")
    print("thread-context", s)
    need(s == 200, "thread-context 200")
    cards = tc.get("commitments", []) if s == 200 else []
    if s == 200:
        for k in ("commitments", "completionPrompts", "pendingClosures", "pendingFollowupDrafts", "pendingActions"):
            need(k in tc, f"thread-context has {k}")
        if a.flag_off:
            need("detection" not in tc, "no detection key while flag off")
        else:
            need(tc.get("detection", {}).get("status") in ("running", "idle"), f"detection key {tc.get('detection')}")
        for c in cards:
            missing = [f for f in REQUIRED_CARD_FIELDS + V14_FIELDS if f not in c]
            need(not missing, f"card '{c.get('title', '?')[:36]}' fields present{(' (missing ' + ','.join(missing) + ')') if missing else ''}")
            if a.flag_off:
                need(all(c.get(f) is None for f in V14_FIELDS), f"  v14 fields null (flag off) on '{c.get('title','?')[:30]}'")
            else:
                need(c.get("holder") and c.get("owner") and "isMe" in c["holder"], f"  holder/owner derived on '{c.get('title','?')[:30]}'")
            print(f"       [{(c.get('outputClass') or '')[:4]}|{c.get('status')}|acc={bool(c.get('acceptedAt'))}] {c.get('title','')[:40]:<40} "
                  f"holder.isMe={c.get('holder') and c['holder'].get('isMe')} order={c.get('agendaOrder')} task={'y' if c.get('taskId') else '-'} "
                  f"sub={c.get('subtaskCount')} thr#={c.get('sourceThreadMessageCount')} nudge={str(c.get('nextFollowUpAt'))[:10]} "
                  f"closure={c.get('closureChannel')} cThr={'y' if c.get('closureThreadId') else '-'}")
        print("  completionPrompts:", [(p["commitmentTitle"][:30], p["confidence"]) for p in tc.get("completionPrompts", [])])
        pc = tc.get("pendingClosures") or {}
        print("  pendingClosures:", {k: (len(v) if isinstance(v, list) else v) for k, v in pc.items()} if isinstance(pc, dict) else pc)
        pa = tc.get("pendingActions") or {}
        print("  pendingActions:", [(t["threadId"][-6:], f"woo={len(t['openWOOs'])}", f"rem={len(t['reminders'])}", f"auto={len(t['autoCompleted'])}", f"confirm={len(t['completionPrompts'])}") for t in pa.get("threads", [])])

    with_task = [c for c in cards if c.get("taskId")]
    if with_task:
        c = with_task[0]
        s, d = get(f"/api/commitments/{c['id']}/display")
        if a.flag_off:
            need(s == 404, "GET /display 404 while flag off")
        else:
            need(s == 200 and d.get("id") == c["id"], f"GET /display for '{c['title'][:30]}'")
            if s == 200:
                print("       display.subtasks:", [(x["title"][:24], x["completed"]) for x in (d.get("subtasks") or [])])
        s, ad = get(f"/api/tasks/{c['taskId']}/awaiting-detail")
        need(s == 200 and "history" in ad, "awaiting-detail (Activity list)")
        if s == 200:
            if not a.flag_off:
                need(all("actor" in h for h in ad["history"]), "history rows carry actor")
            print("       history:", [(h["text"][:36], h.get("actor")) for h in ad["history"]], "followUps:", len(ad.get("followUps", [])))
    woo = [c for c in cards if c.get("outputClass") == "counterparty_commitment" and c.get("taskId")]
    if woo:
        s, ad = get(f"/api/tasks/{woo[0]['taskId']}/awaiting-detail")
        need(s == 200, "awaiting-detail for the accepted WOO")
        if s == 200:
            print("       WOO history:", [(h["text"][:40], h.get("actor")) for h in ad["history"]], "followUps:", len(ad.get("followUps", [])))
    s, ag = get("/api/tasks/agenda")
    need(s == 200, f"agenda {[(x['agendaOrder'], x['title'][:24]) for x in ag] if s == 200 else ag}")

    print("\nRESULT:", "FAIL" if fails else "ok", f"({len(fails)} failing)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
