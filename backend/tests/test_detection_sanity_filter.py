"""v2.6 counterparty sanity post-filter — pure-function tests (no DB, no LLM).

Covers the two demotion rules behind the prompt fixes:
  - third-party hop: counterparty not among the message's actual parties
  - direction inversion: internal sender, external counterparty
and the fail-open contract (recipient_emails=None → untouched).
"""
from app.services.detection.commitment_detector import (
    DetectedCommitment,
    _bare_email,
    _sanity_check_counterparty_atomics,
)


def _woo(**over):
    base = dict(
        type="dependency",
        direction="received",
        explicit_or_implicit="implicit",
        description="Dan to decide on the booth",
        source_text="best approach would be to contact Dan",
        output_class="counterparty_commitment",
        counterparty_name="Dan",
        counterparty_email_or_domain="dan@photon-id.example",
        confidence={"actor": "high", "action": "high"},
    )
    base.update(over)
    return DetectedCommitment(**base)


def test_bare_email():
    assert _bare_email("Jordan Hale <jordan@lumen.example>") == "jordan@lumen.example"
    assert _bare_email("JORDAN@LUMEN.EXAMPLE") == "jordan@lumen.example"
    assert _bare_email("no-at-sign") == ""
    assert _bare_email("") == ""


def test_third_party_hop_demoted():
    # Non-dependency type: a suggested contact wrongly emitted as counterparty.
    c = _woo(type="commitment")
    _sanity_check_counterparty_atomics(
        [c], "alex@acme.com", ["dana@acme.com", "mara@acme.com"], ["acme.com"],
    )
    assert c.confidence["actor"] == "low"
    assert "counterparty_not_in_thread" in c.flags


def test_dependency_third_party_flagged_not_demoted():
    # type="dependency" is prompt-instructed for named-but-not-addressed parties
    # ("Legal will get back to you") — flag for visibility, never demote.
    c = _woo(type="dependency", counterparty_email_or_domain="legal@acme.com")
    _sanity_check_counterparty_atomics(
        [c], "buyer@vendor.com", ["alex@acme.com"], ["acme.com"],
    )
    assert c.confidence["actor"] == "high"
    assert "counterparty_not_in_thread" in c.flags


def test_counterparty_on_thread_untouched():
    c = _woo(counterparty_email_or_domain="dana@acme.com")
    _sanity_check_counterparty_atomics(
        [c], "alex@acme.com", ["Dana <dana@acme.com>"], ["acme.com"],
    )
    assert c.confidence["actor"] == "high"
    assert c.flags == []


def test_direction_inversion_demoted():
    # Internal colleague sends; WOO wrongly names the external customer (a recipient).
    c = _woo(counterparty_email_or_domain="buyer@vendor.com")
    _sanity_check_counterparty_atomics(
        [c], "dana@acme.com", ["buyer@vendor.com", "alex@acme.com"], ["acme.com"],
    )
    assert c.confidence["actor"] == "low"
    assert "direction_inversion_suspect" in c.flags


def test_external_sender_self_commit_untouched():
    # External sender promising the user something — legitimate WOO.
    c = _woo(counterparty_email_or_domain="buyer@vendor.com")
    _sanity_check_counterparty_atomics(
        [c], "buyer@vendor.com", ["alex@acme.com"], ["acme.com"],
    )
    assert c.confidence["actor"] == "high"


def test_outbound_channel_skips_direction_inversion():
    # The user asking an external recipient for something is the CORE outbound
    # WOO case — the inversion rule must never fire on channel="outbound".
    c = _woo(counterparty_email_or_domain="buyer@vendor.com")
    _sanity_check_counterparty_atomics(
        [c], "alex@acme.com", ["buyer@vendor.com"], ["acme.com"],
        channel="outbound",
    )
    assert c.confidence["actor"] == "high"
    assert c.flags == []


def test_fail_open_without_recipients():
    c = _woo()
    _sanity_check_counterparty_atomics([c], "alex@acme.com", None, ["acme.com"])
    assert c.confidence["actor"] == "high"
    assert c.flags == []


def test_internal_and_user_commitments_untouched():
    woo_internal = _woo(counterparty_email_or_domain="__internal__")
    user_c = _woo(output_class="user_commitment", counterparty_email_or_domain="dan@photon-id.example")
    _sanity_check_counterparty_atomics(
        [woo_internal, user_c], "alex@acme.com", ["dana@acme.com"], ["acme.com"],
    )
    assert woo_internal.confidence["actor"] == "high"
    assert user_c.confidence["actor"] == "high"
