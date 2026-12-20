"""Eval runner for the Project Architecture classifier.

Renders each case in tests/architecture_classifier_eval.json through the classifier
prompt, parses the reply, and reports per-class precision for every field. The spec's
validation gate: Domain and Mode at ~80% per-class precision or better before any
analytic that reads them switches on; Subtype and Layer each on their own precision.

Cases come from the handoff spec: verified=true are the worked examples, false are the
candidate examples (not yet verified). Only verified cases count unless --all.

Usage (from backend/):
    GEMINI_API_KEY=... python tests/run_architecture_classifier_eval.py [--all]

Exit code 0 only if Domain and Mode both pass the gate on the scored cases. Real
Lumen data replaces this set once it exists; corrections in History are the test set.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

GATE = 0.8
FIELDS = ("domain", "subtype", "layer", "mode", "initiative_type")
GATED = ("domain", "mode")


def load_cases(include_candidates: bool) -> list[dict]:
    data = json.loads((Path(__file__).parent / "architecture_classifier_eval.json").read_text())
    return [c for c in data["cases"] if include_candidates or c["verified"]]


def score(results: list[tuple[dict, dict | None]]) -> dict:
    """results: (expected, predicted|None). Per field: accuracy, and per predicted class
    precision = correct / predicted-as-class. Unparsed = wrong on every field."""
    report = {}
    for field in FIELDS:
        predicted_as = defaultdict(int)
        correct_as = defaultdict(int)
        correct = 0
        for expected, predicted in results:
            value = (predicted or {}).get(field)
            if value is not None:
                predicted_as[value] += 1
            if value is not None and value == expected[field]:
                correct += 1
                correct_as[value] += 1
        precision = {cls: correct_as[cls] / n for cls, n in predicted_as.items()}
        report[field] = {
            "accuracy": correct / len(results) if results else 0.0,
            "precision": precision,
            "passes_gate": bool(precision) and min(precision.values()) >= GATE,
        }
    return report


def main() -> int:
    from app.services.architecture.classifier import call_gemini, parse
    from app.services.architecture.classifier_prompts import PROMPT

    cases = load_cases("--all" in sys.argv)
    results = []
    for case in cases:
        reply = call_gemini(PROMPT.format(**case["input"]))
        parsed = parse(reply.text if reply else None)
        predicted = None if parsed is None else {
            "domain": parsed.domain, "subtype": parsed.subtype, "layer": parsed.layer,
            "mode": parsed.mode, "initiative_type": parsed.initiative_type,
        }
        results.append((case["expected"], predicted))
        misses = [
            f"{f} (expected {case['expected'][f]!r}, got {(predicted or {}).get(f)!r})"
            for f in FIELDS if (predicted or {}).get(f) != case["expected"][f]
        ]
        print(f"{'OK  ' if not misses else 'MISS'} {case['id']}" + (f"  wrong: {'; '.join(misses)}" if misses else ""))

    report = score(results)
    print()
    for field, r in report.items():
        worst = min(r["precision"].values()) if r["precision"] else 0.0
        print(f"{field:16} accuracy {r['accuracy']:.0%}  worst-class precision {worst:.0%}  gate {'PASS' if r['passes_gate'] else 'FAIL'}")
    return 0 if all(report[f]["passes_gate"] for f in GATED) else 1


if __name__ == "__main__":
    sys.exit(main())
