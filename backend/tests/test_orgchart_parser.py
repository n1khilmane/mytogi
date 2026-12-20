"""Tests for the org-chart parsers (JSON / HTML / CSV)."""
import pytest

from app.services.orgchart.parser import (
    OrgChartParseError,
    parse_any,
    parse_csv,
    parse_html,
    parse_json,
)
from app.services.orgchart.resolver import lookup_by_email, lookup_by_name

# ---------------------------------------------------------------------------
# JSON — flat array
# ---------------------------------------------------------------------------

def test_parse_json_flat_array():
    text = """[
      {"name": "Alice Lee", "email": "alice@acme.com", "title": "CEO", "dept": "Mgmt"},
      {"name": "Bob Hsu", "email": "Bob@Acme.com", "title": "CFO"}
    ]"""
    members = parse_json(text)
    assert len(members) == 2
    assert members[0]["email"] == "alice@acme.com"
    # Lowercase normalisation
    assert members[1]["email"] == "bob@acme.com"
    assert members[1]["dept"] is None


def test_parse_json_dedupes_by_email():
    text = """[
      {"name": "Alice One", "email": "a@x.com"},
      {"name": "Alice Two", "email": "A@X.COM"}
    ]"""
    members = parse_json(text)
    assert len(members) == 1
    # Keeps first occurrence
    assert members[0]["name"] == "Alice One"


# ---------------------------------------------------------------------------
# JSON — nested tree (Lumen shape)
# ---------------------------------------------------------------------------

def test_parse_json_tree_derives_manager_email():
    text = """{
      "name": "CEO", "email": "ceo@x.com",
      "children": [
        {"name": "VP", "email": "vp@x.com", "children": [
          {"name": "IC", "email": "ic@x.com"}
        ]}
      ]
    }"""
    members = parse_json(text)
    emails = {m["email"]: m for m in members}
    assert emails["ceo@x.com"]["managerEmail"] is None
    assert emails["vp@x.com"]["managerEmail"] == "ceo@x.com"
    assert emails["ic@x.com"]["managerEmail"] == "vp@x.com"


def test_parse_json_rejects_rows_without_email():
    text = """[
      {"name": "Has email", "email": "a@x.com"},
      {"name": "No email"}
    ]"""
    members = parse_json(text)
    assert len(members) == 1
    assert members[0]["email"] == "a@x.com"


def test_parse_json_invalid_root_raises():
    with pytest.raises(OrgChartParseError):
        parse_json("\"just a string\"")


# ---------------------------------------------------------------------------
# HTML — extracts `const orgData = {...};` literal
# ---------------------------------------------------------------------------

LUMEN_LIKE_HTML = """
<!DOCTYPE html>
<html><body>
<script>
const orgData = {
  id: "michael",
  name: "Michael Schlagmueller",
  title: "Co-Founder and CEO",
  dept: "Management",
  email: "michael@lumen-instruments.example",
  children: [
    { id: "marlene", name: "Marlene", email: "marlene@lumen-instruments.example",
      title: "Head of People", dept: "People", },
    { id: "steffen", name: "Steffen Osterfeld",
      email: "steffen@lumen-instruments.example",
      title: "Head of Eng", dept: "Engineering", },
  ],
};
</script>
</body></html>
"""


def test_parse_html_lumen_shape():
    members = parse_html(LUMEN_LIKE_HTML)
    assert len(members) == 3
    by_email = {m["email"]: m for m in members}
    assert by_email["marlene@lumen-instruments.example"]["managerEmail"] == "michael@lumen-instruments.example"
    assert by_email["steffen@lumen-instruments.example"]["title"] == "Head of Eng"


def test_parse_html_missing_literal_raises():
    with pytest.raises(OrgChartParseError, match="no `const orgData"):
        parse_html("<html><body>nothing here</body></html>")


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

def test_parse_csv_minimum_columns():
    text = "name,email\nAlice Lee,alice@acme.com\nBob Hsu,bob@acme.com\n"
    members = parse_csv(text)
    assert len(members) == 2
    assert members[0]["title"] is None
    assert members[0]["managerEmail"] is None


def test_parse_csv_with_manager_and_dept():
    text = (
        "name,email,title,manager_email,dept\n"
        "Alice Lee,alice@acme.com,CEO,,Management\n"
        "Bob Hsu,bob@acme.com,VP Eng,alice@acme.com,Engineering\n"
    )
    members = parse_csv(text)
    by_email = {m["email"]: m for m in members}
    assert by_email["bob@acme.com"]["managerEmail"] == "alice@acme.com"
    assert by_email["bob@acme.com"]["dept"] == "Engineering"


def test_parse_csv_missing_required_columns_raises():
    with pytest.raises(OrgChartParseError, match="missing required columns"):
        parse_csv("name,title\nAlice,CEO\n")


def test_parse_csv_no_header_raises():
    with pytest.raises(OrgChartParseError):
        parse_csv("")


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def test_parse_any_dispatches_by_format():
    json_text = '[{"name": "A", "email": "a@x.com"}]'
    assert parse_any(json_text, "json")[0]["email"] == "a@x.com"
    assert parse_any("name,email\nA,a@x.com", "csv")[0]["email"] == "a@x.com"


def test_parse_any_unknown_format_raises():
    with pytest.raises(OrgChartParseError):
        parse_any("anything", "xml")


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------

def test_lookup_by_name_handles_first_token_collision():
    members = [
        {"name": "Steffen Osterfeld", "email": "steffen@x.com"},
        {"name": "Steffen Brandt", "email": "steffen.t@x.com"},
        {"name": "Alice", "email": "a@x.com"},
    ]
    matches = lookup_by_name(members, "Steffen")
    assert len(matches) == 2
    matches = lookup_by_name(members, "Alice")
    assert len(matches) == 1


def test_lookup_by_email_case_insensitive():
    members = [{"name": "A", "email": "a@x.com"}]
    assert lookup_by_email(members, "A@X.COM")["email"] == "a@x.com"
    assert lookup_by_email(members, "missing@x.com") is None


# ---------------------------------------------------------------------------
# Thread-relevance filter (lives in commitment_detector — imported here to
# keep all org-chart-flavoured unit tests in one place).
# ---------------------------------------------------------------------------

from app.services.detection.commitment_detector import _filter_relevant_members  # noqa: E402

THOMAS_DIRECTORY = [
    {"name": "Michael Schlagmueller", "email": "michael@lumen-instruments.example"},
    {"name": "Maya Patel", "email": "maya.patel@lumen-instruments.example"},
    {"name": "Colin Dale", "email": "colin.dale@lumen-instruments.example"},
    {"name": "Nate Brooks", "email": "nate.brooks@lumen-instruments.example"},
    {"name": "Tobias Engel", "email": "tobias.engel@lumen-instruments.example"},
    {"name": "Eric Schmidt", "email": "eric.schmidt@lumen-instruments.example"},
    {"name": "Robin Kuenkel", "email": "robin@lumen-instruments.example"},
]


def test_filter_keeps_only_referenced_members():
    haystack = "From: Maya Patel <maya.patel@lumen-instruments.example>\nSubject: pricing"
    out = _filter_relevant_members(THOMAS_DIRECTORY, haystack)
    emails = {m["email"] for m in out}
    assert emails == {"maya.patel@lumen-instruments.example"}


def test_filter_matches_by_first_name_token():
    haystack = "Colin — please grant access"
    out = _filter_relevant_members(THOMAS_DIRECTORY, haystack)
    assert any(m["email"] == "colin.dale@lumen-instruments.example" for m in out)


def test_filter_avoids_substring_false_positives():
    # "marked" should NOT pull in any name containing "mark" via substring.
    haystack = "I marked the doc as complete."
    out = _filter_relevant_members(THOMAS_DIRECTORY, haystack)
    assert out == []


def test_filter_empty_haystack_returns_empty():
    assert _filter_relevant_members(THOMAS_DIRECTORY, "") == []


def test_filter_caps_at_50():
    big = [{"name": f"Person {i}", "email": f"p{i}@x.com"} for i in range(80)]
    haystack = " ".join(f"p{i}@x.com" for i in range(80))
    out = _filter_relevant_members(big, haystack)
    assert len(out) == 50
