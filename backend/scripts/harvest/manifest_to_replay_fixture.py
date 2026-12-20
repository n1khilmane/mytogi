"""Convert labeled golden-manifest rows into L1 replay scenario fixtures.

A replay fixture pins PIPELINE behavior for one real email: given this email
and this recorded Gemini response, the pipeline must produce this DB end-state.
(The truth label lives in the manifest for L2; here we pin behavior, so even a
false_positive row is a valid regression scenario.)

Usage (from backend/):
    python -m scripts.harvest.manifest_to_replay_fixture --flow commitment_detection --limit 20
"""
import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

GOLDEN_DIR = BACKEND_DIR / "tests" / "fixtures" / "golden"
REPLAY_DIR = BACKEND_DIR / "tests" / "fixtures" / "replay"

MANIFESTS = {
    "commitment_detection": GOLDEN_DIR / "commitment_detection_manifest.jsonl",
}

# Scenarios replay under the prod flag baseline unless the fixture overrides.
PROD_BASELINE = {
    "ENABLE_COMPOSITION_V22": True,
    "ENABLE_COUNTERPARTY_EMAIL_DEDUP": True,
}


def _expected_from_response(raw_response: str) -> dict:
    """Derive conservative DB expectations by parsing the recorded response with
    the production parser (idempotent by design)."""
    from app.services.detection.commitment_detector import parse_detection_response
    from app.services.detection.post_processor import _is_meeting_attendance

    result = parse_detection_response(raw_response or "")
    # Mirror current post-processing suppressions: meeting-attendance atomics
    # are dropped when ENABLE_MEETING_ATTENDANCE_SUPPRESSION (prod baseline: on).
    atomics = [a for a in (result.commitments or []) if not _is_meeting_attendance(a)]
    by_class = {}
    for atomic in atomics:
        by_class[atomic.output_class] = by_class.get(atomic.output_class, 0) + 1
    expected = {
        "email_processed": {"killFilterPassed": True},
        # Composition may merge several user atomics into one commitment, and
        # dedup/suppression may drop counterparty atomics — assert presence
        # per class, not exact counts.
        "min_commitments_by_class": {k: (1 if v else 0) for k, v in by_class.items()},
        "atomic_count_detected": len(atomics),
    }
    if not atomics:
        # True-negative pin: the recorded response found nothing, so the
        # pipeline must persist nothing.
        expected["commitment_count"] = 0
    return expected


def convert_row(row: dict) -> dict | None:
    email = row.get("email") or {}
    if not email.get("body"):
        return None
    account = row["account"]
    message_id = row.get("gmail_message_id") or f"replay{row['invocation_id'][:10]}"
    thread_id = row.get("gmail_thread_id") or message_id
    return {
        "scenario_id": row["case_id"],
        "provenance": {
            "invocation_id": row["invocation_id"],
            "account": account,
            "prompt_version": row["prompt_version"],
            "semiauto_verdict": row["semiauto_label"]["derived_verdict"],
        },
        "user": {
            "email": account,
            "org_domains": [account.split("@")[1]],
        },
        "gmail_message": {
            "id": message_id,
            "threadId": thread_id,
            "subject": email.get("subject") or "",
            "from": email.get("from") or "",
            "to": email.get("to") or account,
            "body": email["body"],
        },
        # The email reached the LLM in prod, so treat its sender as an
        # established correspondent — otherwise the unknown-domain cold-outreach
        # rules (1h-1k) can kill it in the empty replay DB.
        "seed": {
            "sender_reply_history": (
                [email["from"].split("@")[-1].strip("> ").lower()]
                if "@" in (email.get("from") or "") else []
            )
        },
        "llm_calls": [
            {
                "call_site": "detect_commitments",
                "mode": "normal",
                "prompt_version": row["prompt_version"],
                "response_text": row["raw_response"] or "",
            }
        ],
        "flags": dict(PROD_BASELINE),
        "expected": _expected_from_response(row["raw_response"] or ""),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flow", choices=list(MANIFESTS), default="commitment_detection")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--verdicts", default="true_positive,true_positive_edited,false_positive,true_negative_presumed",
                        help="comma-separated semiauto verdicts to include")
    args = parser.parse_args(argv)

    verdicts = set(args.verdicts.split(","))
    manifest_path = MANIFESTS[args.flow]
    out_dir = REPLAY_DIR / args.flow
    out_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    with manifest_path.open(encoding="utf-8") as fh:
        for line in fh:
            if written >= args.limit:
                break
            row = json.loads(line)
            if row["semiauto_label"]["derived_verdict"] not in verdicts:
                continue
            scenario = convert_row(row)
            if scenario is None:
                continue
            path = out_dir / f"{scenario['scenario_id']}.json"
            path.write_text(json.dumps(scenario, ensure_ascii=False, indent=2), encoding="utf-8")
            written += 1
    print(f"wrote {written} scenarios to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
