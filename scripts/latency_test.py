#!/usr/bin/env python3
"""Togi pipeline end-to-end latency test.

Sends N self-emails via SMTP, polls Postgres for each pipeline stage,
prints a per-stage breakdown + saves JSON for aggregation.

Usage:
    GMAIL_APP_PASSWORD='abcd efgh ...' PG_PASSWORD='...' \\
        python3 latency_test.py --runs 5 --gap 60
"""
from __future__ import annotations
import argparse
import json
import os
import smtplib
import ssl
import sys
import time
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage

import psycopg2
import psycopg2.extras

DB_CFG = dict(
    host=os.environ.get("PG_HOST", "127.0.0.1"),
    port=int(os.environ.get("PG_PORT", "5432")),
    dbname="togi",
    user="togi",
)
TEST_EMAIL = "dev@togi.example"
TEST_USER_ID = "cbcf1f2d-aa65-4863-b422-b50957811d10"

POLL_INTERVAL_S = 1.0


def send_test_email(marker, app_password):
    msg = EmailMessage()
    msg["Subject"] = (
        "[LATENCY-TEST-" + marker + "] Reminder: please send Q3 numbers by Friday"
    )
    msg["From"] = TEST_EMAIL
    msg["To"] = TEST_EMAIL
    msg.set_content(
        "Hi,\n\n"
        "This is a reminder. Please can Bob from Acme Corp send the Q3 "
        "numbers spreadsheet by Friday? Following up on the deal review last week.\n\n"
        "Test marker: " + marker + "\n"
    )
    t_send = time.time()
    ctx = ssl.create_default_context()
    with smtplib.SMTP("smtp.gmail.com", 587) as s:
        s.starttls(context=ctx)
        s.login(TEST_EMAIL, app_password)
        s.send_message(msg)
    return t_send, msg["Subject"]


def poll_stages(conn, marker, t_send, timeout_s):
    stages = {}
    email_processed_id = None
    commitment_ids = []
    deadline = t_send + timeout_s

    while time.time() < deadline:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            if "scan_complete" not in stages:
                cur.execute(
                    'SELECT id, "emailId", "processedAt", "killFilterPassed", "killFilterRule" '
                    'FROM emails_processed '
                    'WHERE "userId" = %s AND subject LIKE %s '
                    'ORDER BY "processedAt" DESC LIMIT 1',
                    (TEST_USER_ID, "%" + marker + "%"),
                )
                row = cur.fetchone()
                if row:
                    stages["scan_complete"] = {
                        "ts": row["processedAt"],
                        "email_processed_id": str(row["id"]),
                        "gmail_message_id": row["emailId"],
                        "kill_filter_passed": row["killFilterPassed"],
                        "kill_filter_rule": row["killFilterRule"],
                    }
                    email_processed_id = row["id"]

            if email_processed_id and "scan_complete" in stages:
                cur.execute(
                    'SELECT id, "callSite", "createdAt", "latencyMs", '
                    '"promptTokens", "responseTokens" '
                    'FROM model_invocations '
                    'WHERE "emailProcessedId" = %s '
                    'ORDER BY "createdAt"',
                    (email_processed_id,),
                )
                for inv in cur.fetchall():
                    cs = inv["callSite"]
                    if cs.startswith("detect_commitments") and "detect" not in stages:
                        stages["detect"] = {
                            "ts": inv["createdAt"], "latency_ms": inv["latencyMs"],
                            "call_site": cs,
                            "prompt_tokens": inv["promptTokens"],
                            "response_tokens": inv["responseTokens"],
                        }
                    elif cs == "counterparty_evaluator.per_record" and "per_record" not in stages:
                        stages["per_record"] = {
                            "ts": inv["createdAt"], "latency_ms": inv["latencyMs"],
                            "prompt_tokens": inv["promptTokens"],
                            "response_tokens": inv["responseTokens"],
                        }
                    elif cs == "counterparty_evaluator.coverage_gate" and "coverage_gate" not in stages:
                        stages["coverage_gate"] = {
                            "ts": inv["createdAt"], "latency_ms": inv["latencyMs"],
                            "prompt_tokens": inv["promptTokens"],
                            "response_tokens": inv["responseTokens"],
                        }

                cur.execute(
                    'SELECT id, "createdAt", "outputClass", title '
                    'FROM commitments '
                    'WHERE "userId" = %s AND "sourceId" = %s '
                    'ORDER BY "createdAt"',
                    (TEST_USER_ID, stages["scan_complete"]["gmail_message_id"]),
                )
                rows = cur.fetchall()
                if rows and "persist" not in stages:
                    commitment_ids = [r["id"] for r in rows]
                    stages["persist"] = {
                        "ts": rows[0]["createdAt"],
                        "count": len(rows),
                        "output_classes": [r["outputClass"] for r in rows],
                        "titles": [r["title"] for r in rows],
                    }

                if commitment_ids:
                    cid_str = [str(c) for c in commitment_ids]
                    cur.execute(
                        'SELECT "callSite", "createdAt", "latencyMs", '
                        '"promptTokens", "responseTokens" '
                        'FROM model_invocations '
                        'WHERE "commitmentId" = ANY(%s::uuid[]) AND "callSite" LIKE %s '
                        'ORDER BY "createdAt" LIMIT 1',
                        (cid_str, "score_commitment%"),
                    )
                    row = cur.fetchone()
                    if row and "score" not in stages:
                        stages["score"] = {
                            "ts": row["createdAt"], "latency_ms": row["latencyMs"],
                            "call_site": row["callSite"],
                            "prompt_tokens": row["promptTokens"],
                            "response_tokens": row["responseTokens"],
                        }

                    cur.execute(
                        'SELECT "createdAt" FROM commitment_event_log '
                        'WHERE "commitmentId" = ANY(%s::uuid[]) AND "eventType" = %s '
                        'ORDER BY "createdAt" LIMIT 1',
                        (cid_str, "priority_scored"),
                    )
                    row = cur.fetchone()
                    if row and "final" not in stages:
                        stages["final"] = {"ts": row["createdAt"]}

        if "final" in stages:
            return stages
        if ("scan_complete" in stages and "persist" not in stages
                and time.time() - t_send > 90):
            return stages
        time.sleep(POLL_INTERVAL_S)
    return stages


def fmt_ts(ts):
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.isoformat(timespec="milliseconds")


def offset_s(ts, t_send):
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (ts - datetime.fromtimestamp(t_send, tz=timezone.utc)).total_seconds()


def print_run(marker, t_send, stages):
    print("\n=== LATENCY TEST [" + marker + "] ===")
    t_send_dt = datetime.fromtimestamp(t_send, tz=timezone.utc)
    print("  T_send                   " + ("%-42s" % fmt_ts(t_send_dt)) + " +     0.0s")
    order = [
        ("scan_complete", "T_scan_complete", "Gmail poll + scan"),
        ("detect", "T_detect_done", "detect_commitments LLM"),
        ("persist", "T_commitment_persisted", "commitment persist"),
        ("per_record", "T_per_record_eval", "counterparty per-record LLM"),
        ("coverage_gate", "T_coverage_gate", "coverage gate LLM"),
        ("score", "T_scored", "score_commitment LLM"),
        ("final", "T_final", "priority_scored event"),
    ]
    for key, label, note in order:
        if key not in stages:
            print("  %-24s %-42s    -      (%s - not fired)" % (label, "-", note))
            continue
        s = stages[key]
        ts = s["ts"]
        offset = offset_s(ts, t_send)
        latency = s.get("latency_ms")
        latency_str = ("  [LLM: %.2fs]" % (latency / 1000)) if latency else ""
        tokens = (s.get("prompt_tokens"), s.get("response_tokens"))
        tok_str = ""
        if tokens[0] is not None:
            tok_str = "  [tokens: in=%s out=%s]" % tokens
        print("  %-24s %-42s +%6.1fs  (%s)%s%s" % (
            label, fmt_ts(ts), offset, note, latency_str, tok_str,
        ))

    if "persist" in stages:
        s = stages["persist"]
        print("  -> Created %d commitment(s): %s" % (s["count"], s.get("output_classes", [])))
        for title in s.get("titles", []):
            if title:
                print("     - " + title[:120])

    if "final" in stages:
        total = offset_s(stages["final"]["ts"], t_send)
        print("  TOTAL end-to-end: %.1fs" % total)
    elif "scan_complete" in stages and "persist" not in stages:
        print("  (no commitment produced - detection emitted 0 atomics or kill-filter killed)")


def jsonable(obj):
    if isinstance(obj, datetime):
        return fmt_ts(obj)
    if hasattr(obj, "__str__") and not isinstance(
        obj, (int, float, bool, str, list, tuple, dict, type(None))
    ):
        return str(obj)
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--gap", type=int, default=60)
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    app_password = os.environ.get("GMAIL_APP_PASSWORD")
    pg_password = os.environ.get("PG_PASSWORD")
    if not app_password:
        sys.exit("ERROR: set GMAIL_APP_PASSWORD env var")
    if not pg_password:
        sys.exit("ERROR: set PG_PASSWORD env var")
    DB_CFG["password"] = pg_password

    conn = psycopg2.connect(**DB_CFG)
    conn.autocommit = True

    all_runs = []
    for i in range(args.runs):
        marker = uuid.uuid4().hex[:8]
        print("\n>>> Run %d/%d - marker %s" % (i + 1, args.runs, marker), flush=True)
        try:
            t_send, subject = send_test_email(marker, app_password)
        except Exception as e:
            print("   SEND FAILED: " + str(e))
            continue
        print("    Sent: " + subject, flush=True)
        stages = poll_stages(conn, marker, t_send, args.timeout)
        print_run(marker, t_send, stages)
        all_runs.append({"marker": marker, "t_send": t_send, "stages": stages})
        if i < args.runs - 1:
            print("\n    (waiting %ds before next run...)" % args.gap, flush=True)
            time.sleep(args.gap)

    out_path = "/tmp/latency_results_%d.json" % int(time.time())
    serializable = []
    for r in all_runs:
        srz = {"marker": r["marker"], "t_send": r["t_send"], "stages": {}}
        for k, v in r["stages"].items():
            srz["stages"][k] = {kk: jsonable(vv) for kk, vv in v.items()}
        serializable.append(srz)
    with open(out_path, "w") as f:
        json.dump(serializable, f, indent=2, default=str)
    print("\nResults saved to " + out_path)
    return out_path


if __name__ == "__main__":
    main()
