"""Eval runner for v2.7 RULE D/F — user_commitment actor attribution.

Runs each labeled case in tests/actor_attribution_eval.json through
detect_commitments on the inbound channel (real To/Cc passed, identity block on)
and reports accuracy against should_emit. A case counts as "emitted" when at
least one user_commitment atomic clears medium+ confidence on BOTH actor and
action — the bar the persistence pipeline enforces.

Guards both directions of the Sep 2026 prod cluster: forwarded/group asks
addressed to a colleague must NOT become the user's card, while group threads
where the user IS the named actor must still emit (the PCX false-negative case).

Usage (from backend/):
    GEMINI_API_KEY=... python tests/run_actor_attribution_eval.py

Exit code 0 only if accuracy == 1.0.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

# Make `app` importable when run as a script from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.models import OutputClass  # noqa: E402
from app.services.detection.commitment_detector import detect_commitments  # noqa: E402

_ALLOWED = {"high", "medium"}


def _emitted_user_commitments(result):
    """user_commitment atomics that clear the same medium+ bar production enforces."""
    out = []
    for a in result.commitments or []:
        if (a.output_class or "").lower() != OutputClass.user_commitment.value:
            continue
        conf = a.confidence or {}
        actor_c = str(conf.get("actor", "")).lower()
        action_c = str(conf.get("action", "")).lower()
        if actor_c in _ALLOWED and action_c in _ALLOWED:
            out.append(a)
    return out


async def _run_case(case, user):
    result = await detect_commitments(
        content=case["body"],
        source_type="Email",
        subject=case.get("subject", ""),
        from_address=case["from"],
        to_address=case.get("to", ""),
        cc_address=case.get("cc", ""),
        user_name=user["name"],
        user_email=user["email"],
        user_role="(unknown)",
        org_domains=user["org_domains"],
        channel="inbound",
        user_identity=user["identity"],
        recipient_emails=[
            a.strip()
            for a in f"{case.get('to', '')},{case.get('cc', '')}".split(",")
            if a.strip()
        ],
    )
    return _emitted_user_commitments(result)


async def main():
    path = Path(__file__).resolve().parent / "actor_attribution_eval.json"
    data = json.loads(path.read_text(encoding="utf-8"))

    # Prod runs with these on; the eval must exercise the same prompt blocks
    # (identity/Gate 2 + inbound suppression).
    settings.ENABLE_DETECTION_V22_FIXES = True
    settings.ENABLE_COMPOSITION_V22 = True

    user = {
        "name": data["user_name"],
        "email": data["user_email"],
        "org_domains": data["org_domains"],
        "identity": {
            "primary_email": data["user_email"],
            "email_aliases": [],
            "display_name": data["user_name"],
            "name_variations": [data["user_name"].split()[0]],
            "organization_domains": data["org_domains"],
            "org_members": data.get("org_members", []),
        },
    }

    tp = fp = tn = fn = 0
    rows = []
    for case in data["cases"]:
        try:
            atomics = await _run_case(case, user)
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        emitted = len(atomics) > 0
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
        titles = "; ".join((a.title or a.description or "")[:50] for a in atomics) or "—"
        rows.append((
            case["id"],
            "PASS" if ok else "FAIL",
            f"expect={'task' if expected else 'none'} got={'task' if emitted else 'none'} [{titles}]",
        ))

    print("\n=== Actor Attribution Eval (RULE D/F, detect_v2_7) ===")
    for cid, status, detail in rows:
        print(f"  [{status}] {cid}: {detail}")

    total = tp + fp + tn + fn
    acc = (tp + tn) / total if total else 0.0
    print("\n--- Summary ---")
    print(f"  cases={total}  TP={tp} FP={fp} TN={tn} FN={fn}")
    print(f"  accuracy={acc:.2f}")
    print("  (FP = colleague's ask became the user's card; FN = user's real group-thread task missed)")

    return 0 if acc == 1.0 else 1


if __name__ == "__main__":
    if not os.getenv("GEMINI_API_KEY"):
        print("WARNING: GEMINI_API_KEY not set — detection calls will fail.", file=sys.stderr)
    sys.exit(asyncio.run(main()))
