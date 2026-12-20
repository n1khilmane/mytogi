"""Eval runner for third-party completion detection (someone else in the thread delivered).

Runs each labeled case in tests/completion_third_party_eval.json through
detect_completion(channel='inbound_implicit', sender_role='third_party') with
ENABLE_COMPLETION_THIRD_PARTY forced on, and checks whether match_confidence clears
COMPLETION_THRESHOLD_MEDIUM (the confirm-prompt bar; third-party hits never auto-close)
against should_match. Asserts both that deliveries are caught AND that promises, questions,
acknowledgements, off-topic and wrong-deliverable mails stay below the bar.

Usage (from backend/):
    GEMINI_API_KEY=... python tests/run_completion_third_party_eval.py

Exit code 0 only if accuracy == 1.0, so it can gate enabling the flag.
"""
import asyncio
import json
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
        commitment_counterparty_id="nikolay@partner.example",
        commitment_is_vague=False,
        email_subject=case.get("email_subject", ""),
        email_from=case["email_from"],
        email_to="maya@lumen.test",
        email_body=case["email_body"],
        prior_turn=None,
        channel="inbound_implicit",
        sender_role="third_party",
        sender_relation=case.get("sender_relation", "other"),
        user_identity="Maya Patel <maya@lumen.test>",
    )
    return result.match_confidence


async def main():
    settings.ENABLE_COMPLETION_THIRD_PARTY = True  # force the prompt block on
    bar = settings.COMPLETION_THRESHOLD_MEDIUM

    path = Path(__file__).resolve().parent / "completion_third_party_eval.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]

    tp = fp = tn = fn = 0
    rows = []
    for case in cases:
        try:
            conf = await _run_case(case)
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        matched = conf >= bar
        expected = bool(case["should_match"])
        ok = matched == expected
        if expected and matched:
            tp += 1
        elif expected and not matched:
            fn += 1
        elif not expected and matched:
            fp += 1
        else:
            tn += 1
        rows.append((case["id"], "PASS" if ok else "FAIL",
                     f"expect={'prompt' if expected else 'quiet'} got={'prompt' if matched else 'quiet'} (conf={conf:.2f})"))

    print("\n=== Third-party completion eval ===")
    for cid, status, detail in rows:
        print(f"  [{status}] {cid}: {detail}")
    total = tp + fp + tn + fn
    acc = (tp + tn) / total if total else 0.0
    print(f"\n  tp={tp} fp={fp} tn={tn} fn={fn}  accuracy={acc:.2f}")
    return 0 if total and acc == 1.0 and not any(r[1] == "ERROR" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
