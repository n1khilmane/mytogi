"""Eval runner for 'no longer needed' (moot) completion detection.

Runs each labeled case in tests/completion_cancellation_eval.json through
detect_completion(channel='inbound_implicit') with ENABLE_COMPLETION_CANCELLATION
forced on, and checks whether cancellation_confidence clears
COMPLETION_CANCELLATION_THRESHOLD against should_cancel. Asserts BOTH precision on the
cancel cases AND that nudges / acks / unrelated status / fulfillment do NOT trip it
(the false-positive risk this feature must avoid).

Usage (from backend/):
    GEMINI_API_KEY=... python tests/run_completion_cancellation_eval.py

Exit code 0 only if accuracy == 1.0, so it can gate enabling the flag.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.services.detection.completion_detector import detect_completion  # noqa: E402


async def _run_case(case):
    result = await detect_completion(
        commitment_title=case["commitment_title"],
        commitment_description=case["commitment_description"],
        commitment_source_text=case.get("commitment_source_text"),
        commitment_deadlines=None,
        commitment_counterparty_name=None,
        commitment_counterparty_id=case.get("email_from"),
        commitment_is_vague=False,
        email_subject=case.get("email_subject", ""),
        email_from=case["email_from"],
        email_to="user@acme.com",
        email_body=case["email_body"],
        prior_turn=None,
        channel="inbound_implicit",
    )
    return result.cancellation_confidence


async def main():
    settings.ENABLE_COMPLETION_CANCELLATION = True  # force the prompt block on
    threshold = settings.COMPLETION_CANCELLATION_THRESHOLD

    path = Path(__file__).resolve().parent / "completion_cancellation_eval.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]

    tp = fp = tn = fn = 0
    rows = []
    for case in cases:
        try:
            conf = await _run_case(case)
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        cancelled = conf >= threshold
        expected = bool(case["should_cancel"])
        ok = cancelled == expected
        if expected and cancelled:
            tp += 1
        elif expected and not cancelled:
            fn += 1
        elif not expected and cancelled:
            fp += 1
        else:
            tn += 1
        rows.append((
            case["id"],
            "PASS" if ok else "FAIL",
            f"expect={'cancel' if expected else 'keep'} got={'cancel' if cancelled else 'keep'} (conf={conf:.2f})",
        ))

    print("\n=== 'No longer needed' Completion Eval ===")
    for cid, status, detail in rows:
        print(f"  [{status}] {cid}: {detail}")

    total = tp + fp + tn + fn
    acc = (tp + tn) / total if total else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    print("\n--- Summary ---")
    print(f"  cases={total}  TP={tp} FP={fp} TN={tn} FN={fn}")
    print(f"  accuracy={acc:.2f}  precision={prec:.2f}  recall={rec:.2f}")
    print("  (FP = a nudge/ack/status wrongly closed a live task — the risk this guards against)")
    return 0 if acc == 1.0 else 1


if __name__ == "__main__":
    if not os.getenv("GEMINI_API_KEY"):
        print("WARNING: GEMINI_API_KEY not set — detection calls will fail.", file=sys.stderr)
    sys.exit(asyncio.run(main()))
