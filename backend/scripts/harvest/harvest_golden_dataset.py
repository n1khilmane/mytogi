"""Harvest raw golden-dataset material from production (SELECT-only).

Produces flat JSONL extracts under tests/fixtures/golden/raw/ that
build_manifest.py joins locally into labeled per-flow manifests:

    raw_invocations.jsonl   one row per LLM call (prompt+response+email meta)
    raw_commitments.jsonl   outcome fields for every commitment (labels)
    raw_feedback.jsonl      suggestion_feedback rows (dismiss/edit/FN labels)
    raw_emails.jsonl        emails_processed incl. kill-filter verdicts

Usage (from backend/):
    python -m scripts.harvest.harvest_golden_dataset --flow all --limit 400
    python -m scripts.harvest.harvest_golden_dataset --flow detect --account jordan.hale@lumen-instruments.example
"""
import argparse
import json
from pathlib import Path

from scripts.harvest.prod_query import accounts_sql_array, run_select
from scripts.harvest.reconstruct_body import parse_prompt

DEFAULT_OUT = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "golden" / "raw"

FLOW_CALL_SITES = {
    "detect": ["detect_commitments"],
    "completion": ["detect_completion"],
    "counterparty": [
        "counterparty_evaluator.per_record",
        "counterparty_evaluator.coverage_gate",
        "counterparty_evaluator.responsibility_gate",
    ],
}


def _write_jsonl(path: Path, rows) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def harvest_invocations(accounts_array: str, call_sites, limit: int):
    sites = ", ".join("'" + s + "'" for s in call_sites)
    sql = f"""
        SELECT mi.id, mi."callSite", mi."promptVersion", mi."promptText",
               mi."responseText", mi.success, mi."modelName", mi."createdAt",
               mi."emailProcessedId", mi."commitmentId", mi."runType",
               u.email AS account,
               ep."emailId" AS gmail_message_id, ep."threadId" AS gmail_thread_id,
               ep.subject AS ep_subject, ep."from" AS ep_from,
               ep."killFilterRule", ep."killFilterPassed", ep."commitmentIds", ep.kind
        FROM model_invocations mi
        JOIN users u ON u.id = mi."userId" AND u.email = ANY({accounts_array})
        LEFT JOIN emails_processed ep ON ep.id = mi."emailProcessedId"
        WHERE mi."callSite" IN ({sites})
          AND mi."runType" = 'production'
          AND mi.success
        ORDER BY mi."createdAt" DESC
        LIMIT {int(limit)}
    """
    rows = run_select(sql)
    unparsed = 0
    for row in rows:
        parsed = parse_prompt(row["callSite"], row.get("promptText") or "")
        row["reconstructed"] = parsed
        if parsed is None:
            unparsed += 1
    return rows, unparsed


def harvest_commitments(accounts_array: str):
    sql = f"""
        SELECT c.id, c.title, c.description, c."sourceText", c."outputClass", c.type, c.direction,
               c.status, c."acceptedAt", c."dismissedAt", c."expiredAt", c."expiryReason",
               c."completedAt", c."closureChannel", c."closureConfidence", c."closureReason",
               c."closureSuppressed", c.flags, c.confidence, c.deadlines,
               c."sourceType", c."sourceId", c."sourceThreadId", c."sourceSender",
               c."counterpartyName", c."counterpartyEmailOrDomain", c."counterpartyKind",
               c."compositionOrigin", c."atomicRecord", c."relevanceTier", c."suppressedByGate",
               c."createdAt", u.email AS account
        FROM commitments c
        JOIN users u ON u.id = c."userId" AND u.email = ANY({accounts_array})
        ORDER BY c."createdAt" DESC
    """
    return run_select(sql)


def harvest_feedback(accounts_array: str):
    sql = f"""
        SELECT sf.id, sf."feedbackType", sf.pipeline, sf."reasonCategory", sf."reasonText",
               sf."failureStage", sf."editDiff", sf."originalSuggestion", sf."commitmentId",
               sf."emailProcessedId", sf."commitmentType", sf.flags, sf."createdAt",
               u.email AS account
        FROM suggestion_feedback sf
        JOIN users u ON u.id = sf."userId" AND u.email = ANY({accounts_array})
        ORDER BY sf."createdAt" DESC
    """
    return run_select(sql)


def harvest_counterparty_evaluations(accounts_array: str):
    sql = f"""
        SELECT cre.id, cre."commitmentId", cre."contextId", cre."triggeringMessageId",
               cre."evaluationDecision", cre."decisionConfidence", cre."invocationId",
               cre."coverageGateFired", cre."coverageGateDecision", cre."coverageGateConfidence",
               cre."downstreamOutcome", cre.payload, cre."createdAt",
               u.email AS account
        FROM counterparty_record_evaluations cre
        JOIN users u ON u.id = cre."userId" AND u.email = ANY({accounts_array})
        ORDER BY cre."createdAt" DESC
    """
    return run_select(sql)


def harvest_emails(accounts_array: str, limit: int):
    sql = f"""
        SELECT ep.id, ep."emailId", ep."threadId", ep.subject, ep."from",
               ep."killFilterRule", ep."killFilterPassed", ep."commitmentIds",
               ep."actionItemsExtracted", ep.kind, ep."processedAt",
               u.email AS account
        FROM emails_processed ep
        JOIN users u ON u.id = ep."userId" AND u.email = ANY({accounts_array})
        ORDER BY ep."processedAt" DESC
        LIMIT {int(limit)}
    """
    return run_select(sql)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flow", choices=[*FLOW_CALL_SITES, "all"], default="all")
    parser.add_argument("--account", action="append", default=None,
                        help="restrict to specific authorized account(s); repeatable")
    parser.add_argument("--limit", type=int, default=400, help="max invocations per flow")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    accounts_array = accounts_sql_array(args.account)
    flows = list(FLOW_CALL_SITES) if args.flow == "all" else [args.flow]

    total_unparsed = 0
    for flow in flows:
        rows, unparsed = harvest_invocations(accounts_array, FLOW_CALL_SITES[flow], args.limit)
        n = _write_jsonl(args.out / f"raw_invocations_{flow}.jsonl", rows)
        total_unparsed += unparsed
        print(f"[{flow}] {n} invocations ({unparsed} prompts failed body reconstruction)")

    n = _write_jsonl(args.out / "raw_commitments.jsonl", harvest_commitments(accounts_array))
    print(f"[commitments] {n} rows")
    n = _write_jsonl(args.out / "raw_feedback.jsonl", harvest_feedback(accounts_array))
    print(f"[feedback] {n} rows")
    n = _write_jsonl(args.out / "raw_counterparty_evaluations.jsonl",
                     harvest_counterparty_evaluations(accounts_array))
    print(f"[counterparty_evaluations] {n} rows")
    n = _write_jsonl(args.out / "raw_emails.jsonl", harvest_emails(accounts_array, args.limit * 4))
    print(f"[emails] {n} rows")

    if total_unparsed:
        print(f"WARNING: {total_unparsed} prompts did not match a reconstruction "
              f"template — inspect before building manifests (template drift?)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
