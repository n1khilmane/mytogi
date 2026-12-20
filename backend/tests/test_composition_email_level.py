"""Regression test for email-level Composition.

One multi-ask INBOUND email must collapse into ONE commitment keyed to the sender
(each ask a subtask) instead of splitting per work-relevant counterparty
(Irina / Colin / Robin → 3 cards). Mirrors the real "Photon Counter Hardware License
Server" thread that regressed.

Pure — no LLM, no DB, no prod data. Run:
    cd backend && python -m pytest tests/test_composition_email_level.py -q
or  cd backend && python tests/test_composition_email_level.py
"""
from app.services.detection.commitment_detector import DetectedCommitment
from app.services.detection.composition_layer import compose_user_commitments

_CONF = {"action": "high", "actor": "high", "temporal": "medium", "composite": "medium"}
_ORG = ["lumen-instruments.example"]


def _atom(title, cp_name, cp_email=None):
    return DetectedCommitment(
        type="response", direction="made", explicit_or_implicit="explicit",
        description=title, source_text=title, title=title,
        output_class="user_commitment",
        counterparty_name=cp_name, counterparty_email_or_domain=cp_email,
        confidence=dict(_CONF),
    )


def _robin_email_atomics():
    # 4 asks from Robin's single email, aimed at 3 different parties.
    return [
        _atom("Connect with Irina on the backup person", "Irina"),
        _atom("Arrange a session with Colin on the license tool", "Colin"),
        _atom("Decide who can issue test licenses", "Robin", "robin@lumen-instruments.example"),
        _atom("Confirm the test-license policy with Robin", "Robin", "robin@lumen-instruments.example"),
    ]


def test_email_level_collapses_to_one_master_keyed_to_sender():
    units = compose_user_commitments(
        _robin_email_atomics(), source_message_id="m1", source_channel="email",
        org_domains=_ORG,
        sender_name="Robin Kunkel", sender_email="robin@lumen-instruments.example",
        email_level=True,
    )
    assert len(units) == 1, f"expected 1 master, got {len(units)}"
    u = units[0]
    assert u.is_composed
    assert len(u.atomics) == 4
    assert (u.counterparty_email_or_domain or "").lower() == "robin@lumen-instruments.example"


def test_email_level_off_preserves_per_counterparty_split():
    # Old behavior: Irina + Colin singletons + Robin grouping => 3+ separate units.
    units = compose_user_commitments(
        _robin_email_atomics(), source_message_id="m1", source_channel="email",
        org_domains=_ORG, email_level=False,
    )
    assert len(units) >= 3, f"expected per-counterparty split (>=3), got {len(units)}"
    assert all(len(u.atomics) >= 1 for u in units)


def test_email_level_falls_back_to_dominant_counterparty_without_sender():
    units = compose_user_commitments(
        _robin_email_atomics(), source_message_id="m1", source_channel="email",
        org_domains=_ORG, email_level=True,  # no sender passed
    )
    assert len(units) == 1
    # Robin appears in 2 of 4 atomics -> dominant fallback picks Robin.
    assert (units[0].counterparty_email_or_domain or "").lower() == "robin@lumen-instruments.example"


def test_meetings_unaffected_by_email_level():
    # Non-email source must NOT trigger email-level grouping (R2/R3 path stands).
    units = compose_user_commitments(
        _robin_email_atomics(), source_message_id="m1", source_channel="meeting",
        org_domains=_ORG, email_level=True,
    )
    assert len(units) >= 3, f"meeting should still split per counterparty, got {len(units)}"


def test_single_atomic_is_passthrough():
    units = compose_user_commitments(
        [_atom("Reply to Robin", "Robin", "robin@lumen-instruments.example")],
        source_message_id="m1", source_channel="email", org_domains=_ORG,
        sender_name="Robin", sender_email="robin@lumen-instruments.example", email_level=True,
    )
    assert len(units) == 1 and not units[0].is_composed


if __name__ == "__main__":
    test_email_level_collapses_to_one_master_keyed_to_sender()
    test_email_level_off_preserves_per_counterparty_split()
    test_email_level_falls_back_to_dominant_counterparty_without_sender()
    test_meetings_unaffected_by_email_level()
    test_single_atomic_is_passthrough()
    print("ALL PASS")
