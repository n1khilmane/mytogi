"""UI v4 multi-holder: the other holders ride along as Cc on the follow-up Gmail draft."""
import base64

from app.services.followup.gmail_draft import build_mime_message


def _decode(raw: str) -> str:
    return base64.urlsafe_b64decode(raw.encode()).decode()


def test_cc_header_only_when_given():
    plain = _decode(build_mime_message(to_email="a@x.example", from_email="me@x.example", subject="Hi", body="b"))
    assert "Cc:" not in plain
    with_cc = _decode(build_mime_message(to_email="a@x.example", from_email="me@x.example", subject="Hi", body="b",
                                         cc=["b@x.example", "c@x.example"]))
    assert "Cc: b@x.example, c@x.example" in with_cc


def test_cc_drops_the_resolved_to_the_user_and_aliases():
    """A threaded follow-up replies to the last non-user sender — an extra holder who replied last
    is To, not Cc; the user's own aliases never ride along; case-insensitive, no duplicates."""
    from types import SimpleNamespace

    from app.services.followup.gmail_draft import _dedupe_cc

    user = SimpleNamespace(email="me@x.example")
    import app.auth as auth
    orig = auth.build_user_identity
    auth.build_user_identity = lambda u, db=None: {"email_aliases": ["me.alias@x.example"]}
    try:
        cc = _dedupe_cc(
            ["b@partner.example", "B@partner.example", "ME.alias@x.example", "me@x.example", "c@partner.example", "partner.example"],
            to_email="b@partner.example", user=user, db=None,
        )
    finally:
        auth.build_user_identity = orig
    assert cc == ["c@partner.example"]
    assert _dedupe_cc(None, to_email="b@partner.example", user=user, db=None) is None
