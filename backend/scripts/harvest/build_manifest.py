"""Join the raw prod extracts into labeled per-flow golden manifests.

Reads tests/fixtures/golden/raw/*.jsonl (produced by harvest_golden_dataset),
derives semi-automatic labels from what the user actually did, and writes
reviewable JSONL manifests:

    tests/fixtures/golden/commitment_detection_manifest.jsonl
    tests/fixtures/golden/completion_manifest.jsonl
    tests/fixtures/golden/counterparty_manifest.jsonl

Label semantics (semiauto_label.derived_verdict):
    true_positive          user accepted the detection (or confirmed the close)
    true_positive_edited   accepted after correcting title/desc (editDiff kept)
    false_positive         user dismissed / undid / rejected
    false_negative         user filed 'Togi missed a commitment here'
    true_negative_presumed nothing detected AND no false-negative report
    unlabeled              no user signal — needs judgment labeling

Every row starts human_verified=false; the L2 accuracy scorer only trusts
verified rows, while L1 replay may use any row (regression pinning, not truth).

Usage (from backend/):
    python -m scripts.harvest.build_manifest
"""
import argparse
import json
from collections import Counter
from pathlib import Path

RAW_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "golden" / "raw"
OUT_DIR = RAW_DIR.parent

FLOW_BY_MODE = {
    "normal": "commitment_detection",
    "counterparty": "counterparty_new_record",
    "outbound_delegation": "outbound_delegation",
}


def _read_jsonl(path: Path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _email_block(reconstructed: dict) -> dict:
    return {
        "subject": reconstructed.get("subject"),
        "from": reconstructed.get("from_addr"),
        "to": reconstructed.get("to_addr"),
        "body": reconstructed.get("body"),
        "channel": reconstructed.get("channel"),
        "prior_turn": reconstructed.get("prior_turn"),
    }


def _reconstruct(inv: dict):
    """Re-parse the captured prompt with the CURRENT parsers (raw extracts keep
    promptText, so parser improvements don't require a re-harvest)."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.harvest.reconstruct_body import parse_prompt

    return parse_prompt(inv["callSite"], inv.get("promptText") or "") or inv.get("reconstructed")


# Label tiers — what the eval may score:
#   strong  user action (accept/dismiss/edit/false-negative report) or an
#           auto-close that survived the undo window — statements about the
#           EMAIL, version-independent, score these.
#   weak    absence-derived (prod detected nothing, nobody complained) — NOT
#           ground truth; excluded from precision, routed to review instead.
#   none    no signal at all.
_TIER_BY_SOURCE = {
    "suggestion_feedback": "strong",
    "commitment_status": "strong",
    "mixed": "strong",
    "closure_stood": "strong",
    "closure_suppressed": "strong",
    "absence": "weak",
    "none": "none",
}


def _policy_supersession(raw_response: str):
    """Current-policy transforms: if EVERY user_commitment atomic in the recorded
    response is dropped by a policy that shipped after the label was made, the
    label is superseded — tagged, excluded from scoring, never deleted.

    First (and so far only) encoded policy: meeting-attendance suppression
    (ENABLE_MEETING_ATTENDANCE_SUPPRESSION, prod default ON).
    """
    from app.services.detection.commitment_detector import parse_detection_response
    from app.services.detection.post_processor import _is_meeting_attendance

    try:
        result = parse_detection_response(raw_response or "")
    except Exception:
        return None
    user_atomics = [a for a in (result.commitments or []) if a.output_class == "user_commitment"]
    if user_atomics and all(_is_meeting_attendance(a) for a in user_atomics):
        return "ENABLE_MEETING_ATTENDANCE_SUPPRESSION"
    return None


def _case(inv, flow, email, verdict, source, extra=None):
    row = {
        "case_id": f"{flow}_{inv['id'][:8]}",
        "flow": flow,
        "account": inv["account"],
        "invocation_id": inv["id"],
        "prompt_version": inv["promptVersion"],
        "gmail_message_id": inv.get("gmail_message_id"),
        "gmail_thread_id": inv.get("gmail_thread_id"),
        "email": email,
        "raw_response": inv.get("responseText"),
        "semiauto_label": {
            "source": source,
            "derived_verdict": verdict,
            "label_tier": _TIER_BY_SOURCE.get(source, "none"),
        },
        "human_verified": False,
        "review_notes": "",
    }
    if flow in ("commitment_detection", "counterparty_new_record", "outbound_delegation"):
        superseded = _policy_supersession(inv.get("responseText") or "")
        if superseded:
            row["semiauto_label"]["superseded_by"] = superseded
    if extra:
        row.update(extra)
    return row


def _commitment_verdict(commitment, feedback_by_commitment):
    """Outcome of one detected commitment, from what the user did with it."""
    rows = feedback_by_commitment.get(commitment["id"], [])
    types = {r["feedbackType"] for r in rows}
    if "dismiss" in types:
        reason = next((r["reasonCategory"] for r in rows if r["feedbackType"] == "dismiss"), None)
        return "false_positive", "suggestion_feedback", reason
    if "edit" in types:
        return "true_positive_edited", "suggestion_feedback", None
    if commitment.get("acceptedAt"):
        return "true_positive", "commitment_status", None
    if commitment.get("dismissedAt"):
        return "false_positive", "commitment_status", None
    return "unlabeled", "none", None


def build_detection_manifests(invocations, commitments_by_id, feedback):
    feedback_by_commitment = {}
    fn_by_email = {}
    for row in feedback:
        if row.get("commitmentId"):
            feedback_by_commitment.setdefault(row["commitmentId"], []).append(row)
        if row["feedbackType"] == "false_negative" and row.get("emailProcessedId"):
            fn_by_email.setdefault(row["emailProcessedId"], []).append(row)

    cases = {"commitment_detection": [], "counterparty_new_record": [], "outbound_delegation": []}
    for inv in invocations:
        rec = _reconstruct(inv)
        if not rec:
            continue
        flow = FLOW_BY_MODE.get(rec.get("mode") or "normal", "commitment_detection")
        email = _email_block(rec)

        detected_ids = inv.get("commitmentIds") or []
        detected = [commitments_by_id[cid] for cid in detected_ids if cid in commitments_by_id]

        if detected:
            outcomes = []
            for commitment in detected:
                verdict, source, reason = _commitment_verdict(commitment, feedback_by_commitment)
                outcomes.append({
                    "commitment_id": commitment["id"],
                    "title": commitment.get("title"),
                    "output_class": commitment.get("outputClass"),
                    "verdict": verdict,
                    "label_source": source,
                    "reason_category": reason,
                })
            verdicts = {o["verdict"] for o in outcomes}
            if verdicts == {"unlabeled"}:
                overall, source = "unlabeled", "none"
            elif "false_positive" in verdicts and verdicts <= {"false_positive", "unlabeled"}:
                overall, source = "false_positive", "suggestion_feedback"
            elif "unlabeled" in verdicts:
                overall, source = "mixed_partial", "mixed"
            elif len(verdicts) == 1:
                overall, source = verdicts.pop(), "mixed"
            else:
                overall, source = "mixed", "mixed"
            cases[flow].append(_case(inv, flow, email, overall, source,
                                     extra={"detected_commitments": outcomes}))
        else:
            ep_id = inv.get("emailProcessedId")
            if ep_id and ep_id in fn_by_email:
                cases[flow].append(_case(inv, flow, email, "false_negative", "suggestion_feedback"))
            else:
                cases[flow].append(_case(inv, flow, email, "true_negative_presumed", "absence"))
    return cases


def build_completion_manifest(invocations, commitments_by_id, feedback):
    undo_by_commitment = {}
    for row in feedback:
        if row.get("pipeline") == "completion_v1" and row.get("commitmentId"):
            undo_by_commitment.setdefault(row["commitmentId"], []).append(row)

    cases = []
    for inv in invocations:
        rec = _reconstruct(inv)
        if not rec:
            continue
        email = _email_block(rec)
        commitment = commitments_by_id.get(inv.get("commitmentId") or "")

        extra = {"evaluated_commitment": None}
        verdict, source = "unlabeled", "none"
        if commitment:
            extra["evaluated_commitment"] = {
                "commitment_id": commitment["id"],
                "title": commitment.get("title"),
                "description": commitment.get("description"),
                "source_text": commitment.get("sourceText"),
                "deadlines": commitment.get("deadlines"),
                "counterparty_name": commitment.get("counterpartyName"),
                "counterparty_email_or_domain": commitment.get("counterpartyEmailOrDomain"),
                "flags": commitment.get("flags"),
                "status": commitment.get("status"),
                "closure_channel": commitment.get("closureChannel"),
                "closure_confidence": commitment.get("closureConfidence"),
                "closure_suppressed": commitment.get("closureSuppressed"),
            }
            undo_rows = undo_by_commitment.get(commitment["id"], [])
            undo_types = {r["feedbackType"] for r in undo_rows}
            channel_closed = commitment.get("closureChannel") in ("outbound_match", "inbound_implicit")
            if {"undo", "reject", "reopen"} & undo_types:
                verdict, source = "false_positive", "suggestion_feedback"
            elif channel_closed and commitment.get("status") == "completed":
                verdict, source = "true_positive", "closure_stood"
            elif commitment.get("closureSuppressed"):
                verdict, source = "false_positive", "closure_suppressed"
        cases.append(_case(inv, "completion", email, verdict, source, extra=extra))
    return cases


def build_counterparty_manifest(invocations, commitments_by_id, feedback, evaluations):
    cp_feedback_by_commitment = {}
    for row in feedback:
        if row.get("pipeline") in ("counterparty_v1", "closure_v1") and row.get("commitmentId"):
            cp_feedback_by_commitment.setdefault(row["commitmentId"], []).append(row)

    # per_record/coverage invocations carry no commitmentId directly — the
    # decision rows in counterparty_record_evaluations link back via invocationId.
    evals_by_invocation = {}
    for row in evaluations:
        if row.get("invocationId"):
            evals_by_invocation.setdefault(row["invocationId"], []).append(row)

    cases = []
    for inv in invocations:
        rec = _reconstruct(inv)
        if not rec:
            continue
        email = _email_block(rec)
        sub_flow = inv["callSite"].split(".")[-1]

        verdict, source = "unlabeled", "none"
        eval_rows = evals_by_invocation.get(inv["id"], [])
        linked_commitment_id = inv.get("commitmentId") or next(
            (e["commitmentId"] for e in eval_rows if e.get("commitmentId")), None
        )
        commitment = commitments_by_id.get(linked_commitment_id or "")
        extra = {
            "sub_flow": sub_flow,
            "evaluated_commitment": None,
            "evaluation_decisions": [
                {
                    "commitment_id": e.get("commitmentId"),
                    "decision": e.get("evaluationDecision"),
                    "confidence": e.get("decisionConfidence"),
                    "downstream_outcome": e.get("downstreamOutcome"),
                    "coverage_gate_decision": e.get("coverageGateDecision"),
                }
                for e in eval_rows
            ],
        }
        if commitment:
            extra["evaluated_commitment"] = {
                "commitment_id": commitment["id"],
                "title": commitment.get("title"),
                "status": commitment.get("status"),
                "relevance_tier": commitment.get("relevanceTier"),
                "suppressed_by_gate": commitment.get("suppressedByGate"),
            }
            rows = cp_feedback_by_commitment.get(commitment["id"], [])
            types = {r["feedbackType"] for r in rows}
            if "confirm" in types:
                verdict, source = "true_positive", "suggestion_feedback"
            elif {"dismiss", "reject"} & types:
                verdict, source = "false_positive", "suggestion_feedback"
            elif "false_negative" in types:
                verdict, source = "false_negative", "suggestion_feedback"
        cases.append(_case(inv, "counterparty", email, verdict, source, extra=extra))
    return cases


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)

    commitments = _read_jsonl(args.raw_dir / "raw_commitments.jsonl")
    commitments_by_id = {c["id"]: c for c in commitments}
    feedback = _read_jsonl(args.raw_dir / "raw_feedback.jsonl")

    stats = Counter()

    detect_cases = build_detection_manifests(
        _read_jsonl(args.raw_dir / "raw_invocations_detect.jsonl"), commitments_by_id, feedback
    )
    outputs = {
        "commitment_detection_manifest.jsonl": detect_cases["commitment_detection"],
        "counterparty_new_record_manifest.jsonl": detect_cases["counterparty_new_record"],
        "outbound_delegation_manifest.jsonl": detect_cases["outbound_delegation"],
        "completion_manifest.jsonl": build_completion_manifest(
            _read_jsonl(args.raw_dir / "raw_invocations_completion.jsonl"), commitments_by_id, feedback
        ),
        "counterparty_manifest.jsonl": build_counterparty_manifest(
            _read_jsonl(args.raw_dir / "raw_invocations_counterparty.jsonl"), commitments_by_id,
            feedback, _read_jsonl(args.raw_dir / "raw_counterparty_evaluations.jsonl"),
        ),
    }

    for filename, cases in outputs.items():
        path = args.out_dir / filename
        with path.open("w", encoding="utf-8") as fh:
            for case in cases:
                fh.write(json.dumps(case, ensure_ascii=False) + "\n")
                stats[(filename, case["semiauto_label"]["derived_verdict"])] += 1
        print(f"{filename}: {len(cases)} cases")

    print("\nVerdict breakdown:")
    for (filename, verdict), count in sorted(stats.items()):
        print(f"  {filename:45s} {verdict:22s} {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
