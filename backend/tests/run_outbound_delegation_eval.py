"""Eval runner for the Outbound Delegation detection pass.

Runs each labeled case in tests/outbound_delegation_eval.json through
detect_commitments(detect_outbound_delegation=True) and reports precision /
recall / accuracy against should_emit. A case counts as "emitted" when the pass
returns at least one counterparty_commitment atomic with medium+ confidence on
BOTH actor and action — matching scan_outbound_for_delegation's production filter.

Usage (from backend/):
    GEMINI_API_KEY=... python tests/run_outbound_delegation_eval.py

Exit code 0 only if accuracy == 1.0, so it can gate enabling
ENABLE_OUTBOUND_DELEGATION in CI/staging before flipping it in prod.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

# Make `app` importable when run as a script from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.models import OutputClass  # noqa: E402
from app.services.detection.commitment_detector import detect_commitments  # noqa: E402

_ALLOWED = {"high", "medium"}


def _emitted_woos(result):
    """Counterparty atomics that clear the same medium+ bar production enforces."""
    out = []
    for a in result.commitments or []:
        if (a.output_class or "").lower() != OutputClass.counterparty_commitment.value:
            continue
        conf = a.confidence or {}
        actor_c = str(conf.get("actor", "")).lower()
        action_c = str(conf.get("action", "")).lower()
        if actor_c in _ALLOWED and action_c in _ALLOWED:
            out.append(a)
    return out


async def _run_case(case):
    sender = case["from"]
    domain = sender.split("@", 1)[1] if "@" in sender else "unknown.local"
    result = await detect_commitments(
        content=case["body"],
        source_type="Email",
        subject=case.get("subject", ""),
        from_address=sender,
        to_address=case.get("to", ""),
        user_name=case.get("user_name", "User"),
        user_email=sender,            # outbound: the user IS the sender
        user_role="(unknown)",
        org_domains=[domain],
        channel="outbound",
        detect_outbound_delegation=True,
        # Match prod (scan_outbound_for_delegation passes real recipients) — without
        # this the v2.6 post-filter fails open in eval but fires in prod.
        recipient_emails=[a.strip() for a in case.get("to", "").split(",") if a.strip()],
    )
    return _emitted_woos(result)


async def main():
    path = Path(__file__).resolve().parent / "outbound_delegation_eval.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    default_user = data.get("user_name", "User")

    tp = fp = tn = fn = 0
    rows = []
    for case in cases:
        case.setdefault("user_name", default_user)
        try:
            woos = await _run_case(case)
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        emitted = len(woos) > 0
        expected = bool(case["should_emit"])
        ok = emitted == expected
        if expected and emitted:
            tp += 1
        elif expected and not emitted:
            fn += 1
        elif not expected and emitted:
            fp += 1
        else:
            tn += 1
        titles = "; ".join((w.title or w.description or "")[:50] for w in woos) or "—"
        rows.append((
            case["id"],
            "PASS" if ok else "FAIL",
            f"expect={'WOO' if expected else 'none'} got={'WOO' if emitted else 'none'} [{titles}]",
        ))

    print("\n=== Outbound Delegation Eval ===")
    for cid, status, detail in rows:
        print(f"  [{status}] {cid}: {detail}")

    total = tp + fp + tn + fn
    acc = (tp + tn) / total if total else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    print("\n--- Summary ---")
    print(f"  cases={total}  TP={tp} FP={fp} TN={tn} FN={fn}")
    print(f"  accuracy={acc:.2f}  precision={prec:.2f}  recall={rec:.2f}")
    print("  (FP = spurious WOO from the user's own commitment/ack — the bug this guards against)")

    return 0 if acc == 1.0 else 1


if __name__ == "__main__":
    if not os.getenv("GEMINI_API_KEY"):
        print("WARNING: GEMINI_API_KEY not set — detection calls will fail.", file=sys.stderr)
    sys.exit(asyncio.run(main()))
