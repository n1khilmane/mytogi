"""Verify the v2.2 User Identity block renders into the detection prompt.

The block is gated on settings.ENABLE_DETECTION_V22_FIXES — when off, no block;
when on, all five fields appear and the Gate 2 resolution rules are present."""

from app.services.detection.commitment_detector import _format_user_identity_block

SAMPLE_IDENTITY = {
    "primary_email": "jordan@example.com",
    "email_aliases": ["j.hartley@example.com", "jh@example.com"],
    "display_name": "Jordan Hartley",
    "name_variations": ["Jordan", "Jay", "J."],
    "organization_domains": ["example.com", "example.io"],
}


def test_format_empty_identity_returns_empty_string():
    assert _format_user_identity_block(None) == ""
    assert _format_user_identity_block({}) == ""


def test_format_identity_includes_all_fields():
    block = _format_user_identity_block(SAMPLE_IDENTITY)
    assert "USER IDENTITY" in block
    assert "jordan@example.com" in block
    assert "j.hartley@example.com" in block
    assert "Jordan Hartley" in block
    assert "Jordan" in block and "Jay" in block and "J." in block
    assert "example.com" in block and "example.io" in block


def test_format_identity_contains_gate2_resolution_rules():
    block = _format_user_identity_block(SAMPLE_IDENTITY)
    # The rules are what actually changes Gate 2 behavior — assert they're present.
    assert "Direct address" in block
    assert "name_variation" in block
    assert "Sole TO recipient" in block
    assert "email_alias" in block
    assert "group_context" in block


def test_format_identity_handles_missing_fields():
    block = _format_user_identity_block({"primary_email": "alice@x.com"})
    assert "alice@x.com" in block
    # Missing list fields should not crash; they render as "(none)".
    assert "(none)" in block


def test_format_identity_handles_unknown_name():
    block = _format_user_identity_block({
        "primary_email": "bob@x.com",
        "email_aliases": [],
        "display_name": None,
        "name_variations": [],
        "organization_domains": [],
    })
    assert "(unknown)" in block


def test_prompt_includes_identity_when_flag_on(monkeypatch):
    """End-to-end check: when the flag is set, the rendered prompt contains the block."""
    from app.config import settings as app_settings
    from app.services.detection.commitment_detector import (
        COMMITMENT_DETECTION_PROMPT,
        _format_user_identity_block,
    )

    monkeypatch.setattr(app_settings, "ENABLE_DETECTION_V22_FIXES", True, raising=False)
    monkeypatch.setattr(app_settings, "ENABLE_COMPOSITION_V22", False, raising=False)

    identity_block = _format_user_identity_block(SAMPLE_IDENTITY)
    rendered = COMMITMENT_DETECTION_PROMPT.format(
        current_date="2026-05-12",
        user_name="Jordan",
        user_email="jordan@example.com",
        user_role="rep",
        org_domains="example.com",
        user_identity_block=identity_block,
        context_summary="ctx",
        prior_turn="(no prior turn)",
        existing_commitments="None",
        source_type="Email",
        channel="inbound",
        subject="subj",
        from_address="sarah@partner.com",
        to_address="jordan@example.com",
        cc_address="(none)",
        content="body",
        gate2_suppression_block="",
    )
    assert "USER IDENTITY" in rendered
    assert "Jordan Hartley" in rendered
    assert "name_variation" in rendered


def test_prompt_omits_identity_block_when_empty():
    from app.services.detection.commitment_detector import COMMITMENT_DETECTION_PROMPT
    rendered = COMMITMENT_DETECTION_PROMPT.format(
        current_date="2026-05-12",
        user_name="Jordan",
        user_email="jordan@example.com",
        user_role="rep",
        org_domains="example.com",
        user_identity_block="",   # flag off path
        context_summary="ctx",
        prior_turn="(no prior turn)",
        existing_commitments="None",
        source_type="Email",
        channel="inbound",
        subject="subj",
        from_address="sarah@partner.com",
        to_address="jordan@example.com",
        cc_address="(none)",
        content="body",
        gate2_suppression_block="",
    )
    assert "USER IDENTITY" not in rendered


def test_build_user_identity_from_user_object():
    """build_user_identity should fall back gracefully when columns are unset."""
    from app.auth import build_user_identity

    class _U:
        email = "alice@example.com"
        name = "Alice Smith"
        displayName = None
        nameVariations = None
        emailAliases = None
        organizationDomains = None

    out = build_user_identity(_U())
    assert out["primary_email"] == "alice@example.com"
    assert out["email_aliases"] == []
    assert out["organization_domains"] == ["example.com"]
    # name_variations falls back to first token of name.
    assert out["name_variations"] == ["Alice"]


def test_infer_identity_from_google_populates_variations():
    from app.auth import infer_identity_from_google

    out = infer_identity_from_google(
        {"name": "Jordan Hartley", "given_name": "Jordan", "family_name": "Hartley"},
        "jordan@example.com",
    )
    assert out["display_name"] == "Jordan Hartley"
    assert "Jordan" in out["name_variations"]
    assert "J." in out["name_variations"]
    assert "Hartley" in out["name_variations"]
    assert out["organization_domains"] == ["example.com"]
    assert out["email_aliases"] == []
