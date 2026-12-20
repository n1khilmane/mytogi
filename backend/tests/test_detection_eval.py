"""Scoring + fixture loading for scripts/detection_eval.py. Synthetic data only."""
import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from scripts import detection_eval as de  # noqa: E402


def atom(title="Send report", oc="user_commitment", **kw):
    return {"title": title, "output_class": oc, **kw}


def case(cat, **expect):
    return {"ticket": 1, "category": cat, "expect": expect}


FX = {"source": {"from": "Ann Lee <ann@x.com>", "to": "Bob Ray <bob@y.com>"},
      "user": {"name": "Bob Ray"}, "user_identity": {"org_members": [{"name": "Cara Diaz"}]}}


def test_ownership_fail_when_user_assigned():
    r = de.score_case(case("ownership", user_owns=False), FX, [atom()])
    assert r.status == "fail" and "Send report" in r.detail


def test_ownership_pass_when_none_or_counterparty_only():
    assert de.score_case(case("ownership", user_owns=False), FX, []).status == "pass"
    assert de.score_case(case("ownership", user_owns=False), FX, [atom(oc="counterparty_commitment")]).status == "pass"


def test_project_not_person():
    c = case("ownership", user_owns=False, project_not_person=True)
    bad = de.score_case(c, FX, [atom(oc="counterparty_commitment", context_label="Cara Diaz")])
    assert bad.status == "fail" and "person" in bad.detail
    assert de.score_case(c, FX, [atom(oc="counterparty_commitment", context_label="Hiring")]).status == "pass"
    assert de.score_case(c, FX, [atom(oc="counterparty_commitment", context_label="Cara")]).status == "fail"


def test_detected_true_false_and_classes():
    assert de.score_case(case("detected", detected=True), FX, []).status == "fail"
    assert de.score_case(case("detected", detected=True), FX, [atom()]).status == "pass"
    woo = case("detected", detected=True, classes=["counterparty_commitment"])
    assert de.score_case(woo, FX, [atom()]).status == "fail"
    assert de.score_case(case("detected", detected=False), FX, [atom()]).status == "fail"
    assert de.score_case(case("detected", detected=False), FX, [atom(oc="context_event")]).status == "pass"


def test_title_actor():
    c = case("title_actor", expected_actor="Pat")
    assert de.score_case(c, FX, [atom("Respond to team on invoice")]).status == "fail"
    assert de.score_case(c, FX, [atom("Respond to Pat on invoice")]).status == "pass"
    assert de.score_case(c, FX, []).status == "fail"
    assert de.score_case(case("title_actor", expected_actor=None), FX, [atom("Someone to send")]).status == "fail"
    assert de.score_case(case("title_actor", expected_actor=None), FX, [atom("Lee to send")]).status == "pass"


def test_dedup():
    assert de.score_case(case("dedup", detected=False), FX, [atom()]).status == "fail"
    assert de.score_case(case("dedup", detected=False), FX, []).status == "pass"


def test_edit_fields():
    fx = {**FX, "edit_diff": {"dueDate": {"before": None, "after": "2026-11-20T00:00:00Z"},
                              "estimatedMinutes": {"before": 15, "after": 30}}}
    c = case("edit", fields=["dueDate", "estimate"])
    ok = atom(action_deadline_iso="2026-11-20", estimated_minutes=30)
    assert de.score_case(c, fx, [ok]).status == "pass"
    bad = atom(action_deadline_iso="2026-11-25", estimated_minutes=15)
    r = de.score_case(c, fx, [bad])
    assert r.status == "fail" and "due date" in r.detail and "estimate" in r.detail
    assert de.score_case(c, FX, [ok]).status == "fail"  # nothing to compare against


def test_summarize_and_table():
    rs = [de.CaseResult(1, "ownership", "m1", "pass"), de.CaseResult(2, "ownership", "m1", "fail"),
          de.CaseResult(3, "detected", "m1", "skip"), de.CaseResult(1, "ownership", "m2", "pass")]
    s = de.summarize(rs)
    assert s["m1"]["ownership"] == {"pass": 1, "fail": 1, "skip": 0, "error": 0, "total": 2}
    assert s["m1"]["ALL"]["total"] == 3
    t = de.format_table(s)
    assert "1/2" in t and "skip:1" in t and "m2" in t


def test_expectations_file_valid_and_has_no_free_text():
    cases = de.load_expectations(de.DEFAULT_EXPECTATIONS)
    assert {472, 506, 524, 504, 554} <= {c["ticket"] for c in cases}
    assert all(set(c) <= {"ticket", "category", "expect", "mode", "note", "skip"} for c in cases)
    by = {c["ticket"]: c for c in cases}
    assert by[495]["expect"] == {"user_owns": True}
    assert by[510]["skip"] == "wording-only edit"


def test_run_skips_cases_with_skip_note(tmp_path, monkeypatch):
    exp = tmp_path / "e.json"
    exp.write_text(json.dumps([{"ticket": 7, "category": "title_actor", "expect": {}, "skip": "wording-only edit"}]))
    fx = tmp_path / "f.jsonl"
    de.write_fixtures(fx, [{"ticket": 7, "origin": "captured_prompt", "source": {"body": "x"}}])
    called = []
    monkeypatch.setattr(de, "_detect_for_fixture", lambda *a, **k: called.append(1) or [])
    args = de.argparse.Namespace(expectations=exp, fixtures=fx, model=["m"], ticket=None, json_out=tmp_path / "o.json")
    assert de.cmd_run(args) == 0
    assert not called
    out = json.loads((tmp_path / "o.json").read_text())
    assert out[0]["status"] == "skip" and out[0]["detail"] == "wording-only edit"


def test_export_queries_are_select_only_and_allowlisted(monkeypatch):
    """Every SQL the exporter issues must pass the prod_query guard; capture them with a fake channel."""
    from scripts.harvest import prod_query
    seen = []

    def fake(sql):
        prod_query.assert_select_only(sql)
        seen.append(sql)
        return []
    monkeypatch.setattr(de, "_select", fake)
    res = de.fetch_prod_fixtures({472: {"ticket": 472}}, use_gmail=True)
    assert res == {"fixtures": [], "missing": [472]}
    assert "ANY(ARRAY[" in seen[0] and "googleAccessToken" not in seen[0]


def test_reconstruct_body_handles_cc_line():
    from scripts.harvest.reconstruct_body import parse_prompt
    p = parse_prompt("detect_commitments", _render())
    assert p["cc"] == "c@y.com" and p["body"] == "Please send it\nthanks"


def test_load_expectations_rejects_bad(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"cases": [{"ticket": 1, "category": "nope", "expect": {}}]}))
    with pytest.raises(ValueError):
        de.load_expectations(p)
    p.write_text(json.dumps([case("dedup"), case("dedup")]))
    with pytest.raises(ValueError, match="duplicate"):
        de.load_expectations(p)


def test_fixture_roundtrip_and_dupes(tmp_path):
    p = tmp_path / "sub" / "f.jsonl"
    de.write_fixtures(p, [{"ticket": 5, "source": {"body": "hi"}}, {"ticket": 6}])
    got = de.load_fixtures(p)
    assert got[5]["source"]["body"] == "hi" and set(got) == {5, 6}
    p.write_text('{"ticket": 1}\n\n{"ticket": 1}\n')
    with pytest.raises(ValueError, match="duplicate"):
        de.load_fixtures(p)
    p.write_text("not json\n")
    with pytest.raises(ValueError):
        de.load_fixtures(p)


def _render(**over):
    from app.services.detection.commitment_detector_prompts import COMMITMENT_DETECTION_PROMPT
    kw = dict(current_date="2026-01-01", user_name="Bob", user_email="b@y.com", user_role="r",
              org_domains="y.com", user_identity_block="", context_summary="ctx here",
              prior_turn="prior text", existing_commitments="- thing (pending)", source_type="Email",
              channel="inbound", subject="Subj", from_address="a@x.com", to_address="b@y.com",
              cc_address="c@y.com", content="Please send it\nthanks", gate2_suppression_block="")
    kw.update(over)
    return COMMITMENT_DETECTION_PROMPT.format(**kw)


def test_parse_captured_prompt_against_real_template():
    p = de.parse_captured_prompt(_render())
    assert p["subject"] == "Subj" and p["cc"] == "c@y.com"
    assert p["body"] == "Please send it\nthanks"
    assert p["prior_turn"] == "prior text" and p["existing_commitments"] == "- thing (pending)"
    assert p["context_summary"] == "ctx here" and p["mode"] == "normal"


def test_parse_captured_prompt_placeholders_and_mode():
    p = de.parse_captured_prompt(_render(
        prior_turn="(no prior turn — this is the first message in the thread, or none was fetched)",
        existing_commitments="None", cc_address="(none)"))
    assert p["prior_turn"] is None and p["existing_commitments"] is None and p["cc"] == ""
    assert de.detect_mode("x COUNTERPARTY DETECTION MODE y") == "counterparty"
    assert de.parse_captured_prompt("garbage") is None
