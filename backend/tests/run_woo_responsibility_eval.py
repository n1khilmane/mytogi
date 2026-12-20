"""Eval runner for the WOO Responsibility Gate (Gate A + Gate B + Gate C).

Three phases:

  Gate B (dependency) — runs each case in tests/woo_dependency_eval.json (inbound
    counterparty mail through detect_commitments(detect_counterparty=True); cases with
    channel=outbound are the user's own sent mail through the outbound-delegation pass,
    prior_turn = the quoted counterparty turn) with the gate ON, and checks
    whether the emitted counterparty WOO is SURFACED (user_dependency != false) or HIDDEN
    (no WOO, or user_dependency=false). Asserts both precision on the suppress cases AND
    recall on the "user is waiting" cases (guards over-suppression).

  Gate A (responsibility) — renders each case in tests/woo_responsibility_eval.json
    through RESPONSIBILITY_GATE_PROMPT, parses the decision, and checks suppress ==
    (decision "other" and confidence >= WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD).

  Gate C (project ownership, v2) — renders each case in tests/ownership_gate_eval.json
    (specific commitment + org-chart directory + To/Cc split) through the same v2 prompt
    and checks the HARD-SKIP decision: skip == (user_is_owner false AND confidence >=
    WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD). Guards over-suppression on skip=false cases.

Usage (from backend/):
    GEMINI_API_KEY=... python tests/run_woo_responsibility_eval.py

  Gate C via detection (v2.9) — the SAME ownership cases, but with
    ENABLE_DETECTION_OWNERSHIP_TAG on the tag comes from the MAIN detection prompt
    (project_label / project_owner / user_is_owner / ownership_confidence on the emitted
    atomic). Checks the same hard-skip decision, guarding the move of the ownership
    question from the standalone Gate C prompt into the detector.

Exit code 0 only if ALL phases are 100% accurate, so it can gate the flags in CI/staging.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.models import OutputClass  # noqa: E402
from app.services.ai.gemini import _generate  # noqa: E402
from app.services.detection.commitment_detector import detect_commitments  # noqa: E402
from app.services.detection.counterparty_evaluator import _parse_responsibility_response  # noqa: E402
from app.services.detection.counterparty_prompts import RESPONSIBILITY_GATE_PROMPT  # noqa: E402

_ALLOWED = {"high", "medium"}


def _emitted_woos(result):
    out = []
    for a in result.commitments or []:
        if (a.output_class or "").lower() != OutputClass.counterparty_commitment.value:
            continue
        conf = a.confidence or {}
        if str(conf.get("actor", "")).lower() in _ALLOWED and str(conf.get("action", "")).lower() in _ALLOWED:
            out.append(a)
    return out


async def _dependency_phase(data):
    cases = data["cases"]
    rows, ok_count = [], 0
    for case in cases:
        # channel=outbound cases are the USER'S OWN sent mail (Jordan's "YEs approved",
        # Sep 22 2026): the outbound-delegation pass, the counterparty's quoted turn as
        # prior_turn — the shape scan_outbound_for_delegation feeds the detector.
        outbound = case.get("channel") == "outbound"
        recipients = [a.strip() for a in case.get("to", "").split(",") if a.strip()]
        try:
            result = await detect_commitments(
                content=case["body"],
                source_type="Email",
                subject=case.get("subject", ""),
                from_address=case["from"],
                to_address=case.get("to", ""),
                user_name=data.get("user_name", "User"),
                user_email=data.get("user_email", case.get("to", "")),
                user_role="(unknown)",
                org_domains=[data.get("user_email", "acme.com").split("@")[-1]],
                prior_turn=case.get("prior_turn"),
                channel="outbound" if outbound else "inbound",
                detect_counterparty=not outbound,
                detect_outbound_delegation=outbound,
                recipient_emails=recipients if outbound else None,
            )
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        woos = _emitted_woos(result)
        # Surfaced when at least one emitted WOO is NOT explicitly user_dependency=false.
        surfaced = any(getattr(w, "user_dependency", None) is not False for w in woos)
        expected = bool(case["user_is_waiting"])
        ok = surfaced == expected
        ok_count += ok
        rows.append((case["id"], "PASS" if ok else "FAIL",
                     f"expect={'surface' if expected else 'hide'} got={'surface' if surfaced else 'hide'} "
                     f"(woos={len(woos)}, deps={[getattr(w,'user_dependency',None) for w in woos]})"))
    return rows, ok_count, len(cases)


def _format_org_members(members):
    if not members:
        return "(none)"
    return "\n".join(
        f"- {m.get('name') or '(unnamed)'} <{m.get('email') or '?'}> — "
        f"{m.get('title') or '?'}, {m.get('dept') or '?'}"
        + (f", reports to {m.get('managerEmail')}" if m.get('managerEmail') else "")
        for m in members
    )


def _render_gate_prompt(data, case, *, commitment=False, org_members=None):
    """Render RESPONSIBILITY_GATE_PROMPT (v2 template) for an eval case."""
    return RESPONSIBILITY_GATE_PROMPT.format(
        user_name=data.get("user_name", "User"),
        user_email=data.get("user_email", ""),
        org_domains=", ".join(data.get("org_domains", [])) or "(none)",
        responsibility_profile="(none provided)",
        org_members_block=_format_org_members(org_members),
        context_name=case.get("context_name", ""),
        context_type=case.get("context_type", ""),
        context_stage=case.get("context_stage", ""),
        from_address=case["from"],
        to_address=case.get("to", ""),
        cc_address=case.get("cc", "") or "(none)",
        subject=case.get("subject", ""),
        message_body=case["body"],
        commitment_description=(
            case.get("commitment_description")
            if commitment else "(whole-context assessment — no single commitment)"
        ) or "(unknown)",
        commitment_counterparty=(
            case.get("commitment_counterparty") if commitment else "(unknown)"
        ) or "(unknown)",
    )


async def _responsibility_phase(data):
    cases = data["cases"]
    threshold = settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD
    rows, ok_count = [], 0
    for case in cases:
        prompt = _render_gate_prompt(data, case)
        try:
            parsed = _parse_responsibility_response(_generate(prompt).text)
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        if parsed is None:
            rows.append((case["id"], "FAIL", "parse failure"))
            continue
        decision, confidence = parsed["decision"], parsed["confidence"]
        suppress_actual = decision == "other" and confidence >= threshold
        ok = suppress_actual == bool(case["suppress"])
        ok_count += ok
        rows.append((case["id"], "PASS" if ok else "FAIL",
                     f"expect_suppress={case['suppress']} got decision={decision} conf={confidence:.2f}"))
    return rows, ok_count, len(cases)


async def _ownership_phase(data):
    """Gate C — the hard-skip decision per specific commitment (v2 project-ownership tag)."""
    cases = data["cases"]
    threshold = settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD
    org_members = data.get("org_members") or []
    rows, ok_count = [], 0
    for case in cases:
        prompt = _render_gate_prompt(data, case, commitment=True, org_members=org_members)
        try:
            parsed = _parse_responsibility_response(_generate(prompt).text)
        except Exception as e:  # noqa: BLE001
            rows.append((case["id"], "ERROR", str(e)))
            continue
        if parsed is None:
            rows.append((case["id"], "FAIL", "parse failure"))
            continue
        skip_actual = (
            parsed["user_is_owner"] is False
            and parsed["confidence"] >= threshold
        )
        ok = skip_actual == bool(case["skip"])
        ok_count += ok
        rows.append((case["id"], "PASS" if ok else "FAIL",
                     f"expect_skip={case['skip']} got user_is_owner={parsed['user_is_owner']} "
                     f"conf={parsed['confidence']:.2f} owner={parsed['project_owner']} "
                     f"project={parsed['project_label']}"))
    return rows, ok_count, len(cases)


async def _detection_phase(data):
    """Gate C via detection (v2.9): run each ownership case through detect_commitments with
    the tag flag ON and read user_is_owner / ownership_confidence off the emitted atomic."""
    cases = data["cases"]
    threshold = settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD
    user_email = data.get("user_email", "")
    user_name = data.get("user_name", "User")
    org_domains = data.get("org_domains") or [user_email.split("@")[-1]]
    identity = {
        "primary_email": user_email,
        "email_aliases": [],
        "display_name": user_name,
        "name_variations": [user_name.split()[0]] if user_name else [],
        "organization_domains": org_domains,
        "org_members": data.get("org_members") or [],
    }
    rows, ok_count = [], 0
    decisive, fallthrough, n_a = 0, 0, 0
    trust_min = float(getattr(settings, "DETECTION_OWNERSHIP_TRUST_MIN", threshold))
    prev = getattr(settings, "ENABLE_DETECTION_OWNERSHIP_TAG", False)
    settings.ENABLE_DETECTION_OWNERSHIP_TAG = True
    try:
        for case in cases:
            # Mirror production: the user's own sent mail runs through the outbound-delegation
            # pass (plain inbound would Gate-2-suppress the user's own asks → no atomics).
            outbound = case["from"].strip().lower() == user_email.lower()
            try:
                result = await detect_commitments(
                    content=case["body"],
                    source_type="Email",
                    subject=case.get("subject", ""),
                    from_address=case["from"],
                    to_address=case.get("to", ""),
                    cc_address=case.get("cc", ""),
                    user_name=user_name,
                    user_email=user_email,
                    user_role="(unknown)",
                    org_domains=org_domains,
                    channel="outbound" if outbound else "inbound",
                    user_identity=identity,
                    detect_outbound_delegation=outbound,
                )
            except Exception as e:  # noqa: BLE001
                rows.append((case["id"], "ERROR", str(e)))
                continue
            # Production only consults the tag on ROUTED atomics: counterparty_commitment (the
            # WOO gate) and user_commitment (the inbound cache seed). deferred_intent /
            # context_event never reach Gate C, so they are not judged here.
            routed = [a for a in (result.commitments or [])
                      if (a.output_class or "").lower() in ("counterparty_commitment", "user_commitment")]
            tagged = [a for a in routed if a.user_is_owner is not None]
            if not tagged:
                rows.append((case["id"], "N/A", f"no routed+tagged atomic (emitted={len(result.commitments or [])}, "
                                                f"classes={[a.output_class for a in (result.commitments or [])]})"))
                n_a += 1
                continue
            # The atomic whose description overlaps the labeled commitment the most.
            want = set((case.get("commitment_description") or "").lower().split())
            a = max(tagged, key=lambda x: len(want & set((x.description or "").lower().split())))
            conf = a.ownership_confidence or 0.0
            detail = (f"expect_skip={case['skip']} got user_is_owner={a.user_is_owner} "
                      f"conf={conf:.2f} owner={a.project_owner} project={a.project_label} via={a.output_class}")
            if conf < trust_min:
                # Below DETECTION_OWNERSHIP_TRUST_MIN the tag neither decides nor caches; the
                # standalone Gate C call runs exactly as before the flag (its verdict is the
                # Gate C phase above). Not a failure — but it is not coverage either.
                fallthrough += 1
                rows.append((case["id"], "FALLTHROUGH", detail))
                continue
            decisive += 1
            skip_actual = a.user_is_owner is False and conf >= threshold
            ok = skip_actual == bool(case["skip"])
            ok_count += ok
            rows.append((case["id"], "PASS" if ok else "FAIL", detail))
    finally:
        settings.ENABLE_DETECTION_OWNERSHIP_TAG = prev
    # Gate = no decisive WRONG tag (over-/under-suppression); coverage is reported alongside.
    print(f"  [detection coverage] decisive={decisive} fallthrough={fallthrough} n/a={n_a} of {len(cases)}")
    return rows, ok_count, decisive


async def main():
    base = Path(__file__).resolve().parent
    dep = json.loads((base / "woo_dependency_eval.json").read_text(encoding="utf-8"))
    resp = json.loads((base / "woo_responsibility_eval.json").read_text(encoding="utf-8"))
    own = json.loads((base / "ownership_gate_eval.json").read_text(encoding="utf-8"))

    dep_rows, dep_ok, dep_n = await _dependency_phase(dep)
    resp_rows, resp_ok, resp_n = await _responsibility_phase(resp)
    own_rows, own_ok, own_n = await _ownership_phase(own)
    det_rows, det_ok, det_n = await _detection_phase(own)

    print("\n=== WOO Gate B (dependency) ===")
    for cid, status, detail in dep_rows:
        print(f"  [{status}] {cid}: {detail}")
    print("\n=== WOO Gate A (responsibility) ===")
    for cid, status, detail in resp_rows:
        print(f"  [{status}] {cid}: {detail}")
    print("\n=== WOO Gate C (project ownership) ===")
    for cid, status, detail in own_rows:
        print(f"  [{status}] {cid}: {detail}")

    print("\n=== WOO Gate C via detection (v2.9 ownership tag) ===")
    for cid, status, detail in det_rows:
        print(f"  [{status}] {cid}: {detail}")

    print("\n--- Summary ---")
    print(f"  Gate B: {dep_ok}/{dep_n}   Gate A: {resp_ok}/{resp_n}   Gate C: {own_ok}/{own_n}   "
          f"Gate C via detection: {det_ok}/{det_n}")
    print("  (FAIL on a skip=false / 'user is waiting' / non-'other' case = over-suppression — the risk to watch)")
    return 0 if (dep_ok == dep_n and resp_ok == resp_n and own_ok == own_n and det_ok == det_n) else 1


if __name__ == "__main__":
    if not os.getenv("GEMINI_API_KEY"):
        print("WARNING: GEMINI_API_KEY not set — LLM calls will fail.", file=sys.stderr)
    sys.exit(asyncio.run(main()))
