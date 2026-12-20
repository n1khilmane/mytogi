"""Unified L2 eval runner — measures live detection quality against the golden
manifests and the hand-labeled mini eval sets, one CLI for every flow.

Live Gemini calls (uses GEMINI_API_KEY from env/.env — same model as prod
unless --model). Rough cost: full run ≈ $0.50 at gemini-2.5-flash prices.

Usage (from backend/):
    python -m tests.eval_runner --flow all --limit 50
    python -m tests.eval_runner --flow commitment_detection --limit 25
    python -m tests.eval_runner --flow all --dry-run          # counts + cost, no API calls
    python -m tests.eval_runner --flow legacy                 # the 3 dark-flag gate evals

Flows:
    commitment_detection  re-detect harvested emails, compare vs semiauto/human labels
    completion            re-classify harvested (commitment, email) pairs vs closure outcomes
    outbound_question     tests/outbound_question_eval.json (dark-flag gate, was orphaned)
    legacy                wraps run_outbound_delegation_eval / run_woo_responsibility_eval /
                          run_completion_cancellation_eval as subprocesses
Accuracy scoring trusts human_verified rows; with --trust-semiauto (default ON
until the review pass lands) semiauto-labeled rows count too, flagged in the report.
"""
import argparse
import asyncio
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

GOLDEN_DIR = BACKEND_DIR / "tests" / "fixtures" / "golden"
REPORT_DIR = BACKEND_DIR / "tests" / "eval_reports"

# gemini-2.5-flash, Aug 2026 ($/1M tokens) — update alongside pricing changes.
PRICE_IN, PRICE_OUT = 0.30, 2.50


class BudgetExceeded(Exception):
    pass


class CostTracker:
    """Accumulates ACTUAL token usage from every _generate call and enforces a
    hard spend cap — a call is refused the moment the cap is crossed."""

    def __init__(self, budget_usd=None):
        self.budget = budget_usd
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def cost(self) -> float:
        return (self.tokens_in * PRICE_IN + self.tokens_out * PRICE_OUT) / 1_000_000

    def precheck(self):
        if self.budget is not None and self.cost() >= self.budget:
            raise BudgetExceeded(
                f"budget ${self.budget:.2f} reached at ${self.cost():.4f} "
                f"after {self.calls} calls — refusing further API calls"
            )

    def record(self, result, prompt: str):
        self.calls += 1
        # GenerateResult carries usage metadata; fall back to a chars/4 estimate.
        self.tokens_in += result.prompt_tokens or max(1, len(prompt) // 4)
        self.tokens_out += result.response_tokens or max(1, len(result.text or "") // 4)

    def summary(self) -> dict:
        return {
            "api_calls": self.calls,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "actual_cost_usd": round(self.cost(), 4),
            "budget_usd": self.budget,
        }


def _install_cost_tracking(tracker: CostTracker):
    """Wrap the module-local _generate in each detection module (they import it
    by value, so wrapping gemini itself would miss them)."""
    import app.services.detection.commitment_detector as commitment_detector
    import app.services.detection.completion_detector as completion_detector

    for module in (commitment_detector, completion_detector):
        original = module._generate

        def wrapped(prompt, model_name=None, _original=original):
            tracker.precheck()
            result = _original(prompt, model_name)
            tracker.record(result, prompt)
            return result

        module._generate = wrapped
AVG_TOKENS = {  # (input, output) measured from prod model_invocations
    "commitment_detection": (4680, 189),
    "completion": (2133, 70),
    "outbound_question": (3000, 150),
}

TARGETS = {
    # spec 03-spec-detection.md: auto-close precision >= 0.95, recall >= 0.50
    "completion": {"precision": 0.95, "recall": 0.50},
    # spam bias: under-detect > false positives; report-only targets
    "commitment_detection": {"precision": 0.80, "recall": 0.80},
    "outbound_question": {"accuracy": 1.0},
}

POSITIVE_VERDICTS = {"true_positive", "true_positive_edited", "false_negative"}
NEGATIVE_VERDICTS = {"false_positive", "true_negative_presumed"}


def _load_manifest(name: str, limit: int, trust_semiauto: bool):
    path = GOLDEN_DIR / name
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if row.get("human_verified") or trust_semiauto:
                rows.append(row)
    return rows[:limit] if limit else rows


def _metrics(tp, fp, fn, tn):
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    total = tp + fp + fn + tn
    accuracy = (tp + tn) / total if total else None
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": precision, "recall": recall, "accuracy": accuracy}


def _surviving_user_commitments(result) -> list:
    """Mirror the pipeline's current-policy post-processing on raw detection
    output, so 'detected' means 'would actually persist', not 'LLM emitted an
    atomic'. Keeps the eval honest about what the product would do."""
    from app.config import settings
    from app.services.detection.post_processor import _is_meeting_attendance

    atomics = [a for a in (result.commitments or []) if a.output_class == "user_commitment"]
    if settings.ENABLE_MEETING_ATTENDANCE_SUPPRESSION:
        atomics = [a for a in atomics if not _is_meeting_attendance(a)]
    return atomics


def _split_detection_rows(trust_semiauto):
    """strong → scored assertions; weak (presumed negatives) → discovery bucket;
    superseded-by-policy → excluded (counted)."""
    rows = _load_manifest("commitment_detection_manifest.jsonl", 0, trust_semiauto)
    strong, weak, superseded = [], [], []
    for row in rows:
        label = row["semiauto_label"]
        if label.get("superseded_by"):
            superseded.append(row)
        elif (label["derived_verdict"] in POSITIVE_VERDICTS | NEGATIVE_VERDICTS
              and label.get("label_tier") == "strong"):
            strong.append(row)
        elif label.get("label_tier") == "weak":
            weak.append(row)
    return strong, weak, superseded


async def eval_commitment_detection(limit, model, trust_semiauto, concurrency,
                                    include_weak=False):
    """Should this email yield a user commitment? Scored ONLY on strong labels
    (user actions — version-independent truth). Weak presumed-negatives run
    only with include_weak and land in novel_detections for review, never in
    precision. Policy-superseded labels are excluded and counted."""
    from app.services.detection.commitment_detector import detect_commitments

    strong, weak, superseded = _split_detection_rows(trust_semiauto)
    strong = strong[:limit] if limit else strong
    weak = (weak[:limit] if limit else weak) if include_weak else []
    semaphore = asyncio.Semaphore(concurrency)

    async def run_case(row):
        email = row["email"]
        expected_positive = row["semiauto_label"]["derived_verdict"] in POSITIVE_VERDICTS
        async with semaphore:
            result = await detect_commitments(
                content=email["body"],
                source_type="Email",
                subject=email.get("subject") or "",
                from_address=email.get("from") or "",
                to_address=email.get("to") or "",
                user_email=row["account"],
                org_domains=[row["account"].split("@")[1]],
                prior_turn=email.get("prior_turn") or None,
            )
        surviving = _surviving_user_commitments(result)
        return (row["case_id"], expected_positive, bool(surviving),
                row["prompt_version"], [a.title for a in surviving])

    raw_results = await asyncio.gather(*(run_case(r) for r in strong + weak),
                                       return_exceptions=True)
    budget_hit = any(isinstance(r, BudgetExceeded) for r in raw_results if not isinstance(r, tuple))
    errors = sum(1 for r in raw_results
                 if isinstance(r, Exception) and not isinstance(r, BudgetExceeded))
    valid = [r for r in raw_results if isinstance(r, tuple)]
    strong_ids = {r["case_id"] for r in strong}
    scored = [r for r in valid if r[0] in strong_ids]
    discovery = [r for r in valid if r[0] not in strong_ids]

    tp = sum(1 for _, want, got, _, _ in scored if want and got)
    fp = sum(1 for _, want, got, _, _ in scored if not want and got)
    fn = sum(1 for _, want, got, _, _ in scored if want and not got)
    tn = sum(1 for _, want, got, _, _ in scored if not want and not got)

    by_version = {}
    for _, want, got, version, _ in scored:
        bucket = by_version.setdefault(version, {"n": 0, "correct": 0})
        bucket["n"] += 1
        bucket["correct"] += int(want == got)

    cases = [{"case_id": cid, "expected_positive": want, "detected": got,
              "agrees": want == got, "prompt_version": version}
             for cid, want, got, version, _ in scored]
    novel = [{"case_id": cid, "detected_titles": titles}
             for cid, want, got, version, titles in discovery if got]
    return {
        "n": len(scored), "correct": tp + tn, "errors": errors,
        "budget_truncated": budget_hit,
        "skipped_superseded": len(superseded),
        "superseded_case_ids": [r["case_id"] for r in superseded],
        "weak_ran": len(discovery),
        "novel_detections_for_review": novel,
        "by_version": by_version,
        **_metrics(tp, fp, fn, tn),
        "cases": cases,
    }


async def eval_completion(limit, model, trust_semiauto, concurrency, include_weak=False):
    """Would the classifier auto-close correctly? TP label = closure stood,
    FP label = user undid it / suppressed."""
    from app.config import settings
    from app.services.detection.completion_detector import detect_completion

    rows = _completion_rows(trust_semiauto)
    rows = rows[:limit] if limit else rows
    semaphore = asyncio.Semaphore(concurrency)

    async def run_case(row):
        email = row["email"]
        commitment = row["evaluated_commitment"]
        should_close = row["semiauto_label"]["derived_verdict"] == "true_positive"
        channel = commitment.get("closure_channel") or "outbound_match"
        async with semaphore:
            result = await detect_completion(
                commitment_title=commitment.get("title") or "",
                commitment_description=commitment["description"],
                commitment_source_text=commitment.get("source_text"),
                commitment_deadlines=commitment.get("deadlines"),
                commitment_counterparty_name=commitment.get("counterparty_name"),
                commitment_counterparty_id=commitment.get("counterparty_email_or_domain"),
                commitment_is_vague="low_specificity" in (commitment.get("flags") or []),
                email_subject=email.get("subject") or "",
                email_from=email.get("from") or "",
                email_to=email.get("to") or "",
                email_body=email["body"],
                prior_turn=email.get("prior_turn") or None,
                channel=channel,
            )
        would_close = (
            result.match_confidence >= settings.COMPLETION_THRESHOLD_HIGH
            and result.coverage == "full"
        )
        return row["case_id"], should_close, would_close, result.match_confidence

    raw_results = await asyncio.gather(*(run_case(r) for r in rows), return_exceptions=True)
    results = [r for r in raw_results if isinstance(r, tuple)]
    budget_hit = any(isinstance(r, BudgetExceeded) for r in raw_results if not isinstance(r, tuple))
    errors = sum(1 for r in raw_results
                 if isinstance(r, Exception) and not isinstance(r, BudgetExceeded))
    tp = sum(1 for _, want, got, _ in results if want and got)
    fp = sum(1 for _, want, got, _ in results if not want and got)
    fn = sum(1 for _, want, got, _ in results if want and not got)
    tn = sum(1 for _, want, got, _ in results if not want and not got)
    cases = [{"case_id": cid, "should_close": want, "would_close": got,
              "confidence": conf, "agrees": want == got}
             for cid, want, got, conf in results]
    return {"n": len(results), "correct": tp + tn, "errors": errors,
            "budget_truncated": budget_hit, **_metrics(tp, fp, fn, tn), "cases": cases}


async def eval_outbound_question(limit, model, trust_semiauto, concurrency, include_weak=False):
    """The orphaned dark-flag gate: outbound recipient-directed questions must
    not become user commitments when ENABLE_OUTBOUND_QUESTION_SUPPRESSION is on."""
    from app.config import settings
    from app.services.detection.commitment_detector import detect_commitments

    dataset = json.loads((BACKEND_DIR / "tests" / "outbound_question_eval.json").read_text(encoding="utf-8"))
    cases = dataset["cases"][:limit] if limit else dataset["cases"]

    original = settings.ENABLE_OUTBOUND_QUESTION_SUPPRESSION
    settings.ENABLE_OUTBOUND_QUESTION_SUPPRESSION = True
    budget_hit = False
    try:
        results = []
        for case in cases:
            try:
                result = await detect_commitments(
                    content=case["content"],
                    source_type="Email",
                    subject=case.get("subject", ""),
                    from_address="user@example.com",
                    to_address="counterparty@acme.com",
                    user_email="user@example.com",
                    channel="outbound",
                )
            except BudgetExceeded:
                budget_hit = True
                break
            detected = any(a.output_class == "user_commitment" for a in (result.commitments or []))
            results.append((case.get("note", case["content"][:40]), case["expect_user_commitment"], detected))
    finally:
        settings.ENABLE_OUTBOUND_QUESTION_SUPPRESSION = original

    correct = sum(1 for _, want, got in results if want == got)
    return {
        "n": len(results),
        "correct": correct,
        "budget_truncated": budget_hit,
        "accuracy": correct / len(results) if results else None,
        "cases": [{"case": c, "expected": want, "detected": got, "agrees": want == got}
                  for c, want, got in results],
    }


LEGACY_SCRIPTS = {
    "outbound_delegation": "run_outbound_delegation_eval.py",
    "woo_responsibility": "run_woo_responsibility_eval.py",
    "completion_cancellation": "run_completion_cancellation_eval.py",
}


def run_legacy_evals():
    results = {}
    for name, script in LEGACY_SCRIPTS.items():
        try:
            proc = subprocess.run(
                [sys.executable, str(BACKEND_DIR / "tests" / script)],
                capture_output=True, text=True, cwd=str(BACKEND_DIR), timeout=1800,
            )
        except subprocess.TimeoutExpired:
            # One hung script must not lose the report for flows that finished.
            results[name] = {"passed": False, "tail": "timeout after 1800s"}
            continue
        results[name] = {
            "passed": proc.returncode == 0,
            "tail": "\n".join(proc.stdout.splitlines()[-8:]),
        }
    return results


def _estimate_cost(flow, n):
    tokens_in, tokens_out = AVG_TOKENS.get(flow, (3000, 150))
    return (n * tokens_in * PRICE_IN + n * tokens_out * PRICE_OUT) / 1_000_000


def _completion_rows(trust_semiauto):
    """Single source of truth for which completion cases are runnable —
    shared by eval_completion and the dry-run counter so counts can't drift."""
    return [
        r for r in _load_manifest("completion_manifest.jsonl", 0, trust_semiauto)
        if r["semiauto_label"]["derived_verdict"] in ("true_positive", "false_positive")
        and (r.get("evaluated_commitment") or {}).get("description")
        and (r["email"] or {}).get("body")
    ]


def _flow_counts(limit, trust_semiauto, include_weak=False):
    strong, weak, _ = _split_detection_rows(trust_semiauto)
    detection_rows = strong + (weak if include_weak else [])
    completion_rows = _completion_rows(trust_semiauto)
    question_cases = json.loads(
        (BACKEND_DIR / "tests" / "outbound_question_eval.json").read_text(encoding="utf-8")
    )["cases"]
    def clip(rows):
        return rows[:limit] if limit else rows
    return {
        "commitment_detection": len(clip(detection_rows)),
        "completion": len(clip(completion_rows)),
        "outbound_question": len(clip(question_cases)),
    }


def _check_targets(flow, metrics):
    verdicts = {}
    for metric, target in TARGETS.get(flow, {}).items():
        value = metrics.get(metric)
        verdicts[metric] = {"value": value, "target": target,
                            "pass": (value is not None and value >= target)}
    return verdicts


async def _run(args):
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "model": args.model,
        "trust_semiauto": args.trust_semiauto,
        "flows": {},
    }
    flows = (["commitment_detection", "completion", "outbound_question", "legacy"]
             if args.flow == "all" else [args.flow])

    if args.dry_run:
        counts = _flow_counts(args.limit, args.trust_semiauto, args.include_weak)
        total = 0.0
        for flow in flows:
            if flow == "legacy":
                print(f"{'legacy (3 scripts)':25s} ~25 cases    ~$0.05")
                total += 0.05
                continue
            n = counts.get(flow, 0)
            cost = _estimate_cost(flow, n)
            total += cost
            print(f"{flow:25s} {n:4d} cases    ~${cost:.2f}")
        print(f"{'TOTAL':25s} {'':10s} ~${total:.2f}")
        return 0

    from app.config import settings
    concurrency = getattr(settings, "COMPLETION_CLASSIFIER_CONCURRENCY", 5)
    if args.model:
        from app.services.ai import gemini
        # Verified: both detectors call _generate(prompt) with no explicit
        # model_name, and gemini._generate reads DEFAULT_MODEL at call time —
        # so this module-global override reaches every eval call site. If a
        # detector ever passes an explicit model_name, thread args.model
        # through the detect_* calls instead.
        gemini.DEFAULT_MODEL = args.model

    tracker = CostTracker(args.budget_usd)
    _install_cost_tracking(tracker)
    report["budget_usd"] = args.budget_usd

    runners = {
        "commitment_detection": eval_commitment_detection,
        "completion": eval_completion,
        "outbound_question": eval_outbound_question,
    }
    exit_code = 0
    for flow in flows:
        if flow == "legacy":
            # legacy scripts run in subprocesses (untracked) — gate on remaining
            # budget using their ~$0.05 estimate.
            if args.budget_usd is not None and tracker.cost() + 0.05 >= args.budget_usd:
                print(f"[legacy] SKIPPED — ${tracker.cost():.2f} spent, "
                      f"< $0.05 headroom under ${args.budget_usd:.2f} budget")
                report["flows"]["legacy"] = {"skipped": "budget headroom"}
                continue
            legacy = run_legacy_evals()
            report["flows"]["legacy"] = legacy
            for name, res in legacy.items():
                status = "PASS" if res["passed"] else "FAIL"
                print(f"[legacy:{name}] {status}")
                if not res["passed"]:
                    exit_code = 1
            continue
        print(f"[{flow}] running…")
        metrics = await runners[flow](args.limit, args.model, args.trust_semiauto, concurrency,
                                      include_weak=args.include_weak)
        targets = _check_targets(flow, metrics)
        report["flows"][flow] = {**metrics, "targets": targets}
        parts = [f"n={metrics['n']}"]
        if metrics.get("correct") is not None:
            parts.append(f"correct={metrics['correct']}/{metrics['n']}")
        for key in ("precision", "recall", "accuracy"):
            if metrics.get(key) is not None:
                parts.append(f"{key}={metrics[key]:.2f}")
        if metrics.get("errors"):
            parts.append(f"errors={metrics['errors']}")
        if metrics.get("budget_truncated"):
            parts.append("TRUNCATED(budget)")
        if metrics.get("skipped_superseded"):
            parts.append(f"superseded={metrics['skipped_superseded']}")
        if metrics.get("novel_detections_for_review"):
            parts.append(f"novel_for_review={len(metrics['novel_detections_for_review'])}/{metrics.get('weak_ran', 0)}")
        for metric, verdict in targets.items():
            if not verdict["pass"]:
                exit_code = 1
                parts.append(f"MISS {metric} target {verdict['target']}")
        print(f"[{flow}] " + "  ".join(parts))
        print(f"[spend] ${tracker.cost():.4f} after {tracker.calls} calls "
              f"({tracker.tokens_in:,} in / {tracker.tokens_out:,} out)")

    report["spend"] = tracker.summary()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = args.report_path or (REPORT_DIR / f"{stamp}.json")
    Path(report_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"report -> {report_path}")
    return exit_code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--flow", default="all",
                        choices=["all", "commitment_detection", "completion",
                                 "outbound_question", "legacy"])
    parser.add_argument("--model", default=None, help="override model (default: prod model)")
    parser.add_argument("--limit", type=int, default=50, help="max cases per flow (0 = all)")
    parser.add_argument("--dry-run", action="store_true", help="counts + cost estimate only")
    parser.add_argument("--trust-semiauto", action="store_true", default=True,
                        help="score semiauto-labeled rows too (default until review pass)")
    parser.add_argument("--verified-only", dest="trust_semiauto", action="store_false")
    parser.add_argument("--report-path", default=None)
    parser.add_argument("--budget-usd", type=float, default=None,
                        help="hard spend cap — API calls are refused once actual "
                             "token cost crosses this")
    parser.add_argument("--include-weak", action="store_true",
                        help="also run presumed-negative (weak-label) detection cases; "
                             "their hits land in novel_detections_for_review, never in precision")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
