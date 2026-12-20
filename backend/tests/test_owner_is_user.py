"""Pure tests for the WOO-dismiss owner-correction matcher (review finding on #27)."""
from types import SimpleNamespace

from app.routes.commitments.lifecycle import _owner_is_user


def _user(email="a@x.com", name="Anish Mane", aliases=None, variations=None):
    return SimpleNamespace(
        id=1, email=email, name=name, displayName=name, emailAliases=aliases or [],
        nameVariations=variations, organizationDomains=None,
    )


def test_email_match_is_equality_not_substring():
    u = _user()
    assert _owner_is_user("ana@x.com", u, None) is False      # was True with substring
    assert _owner_is_user("a@x.com", u, None) is True
    assert _owner_is_user("Anish Mane <A@X.com>", u, None) is True
    assert _owner_is_user("bob@x.com", u, None) is False


def test_name_matches_first_name_and_variations():
    u = _user(variations=["Ani"])
    assert _owner_is_user("Anish", u, None) is True          # was False (exact only)
    assert _owner_is_user("anish mane", u, None) is True
    assert _owner_is_user("Ani", u, None) is True
    assert _owner_is_user("Carol", u, None) is False


def test_pronouns_and_empty():
    u = _user()
    assert _owner_is_user("me", u, None) is True
    assert _owner_is_user("   ", u, None) is None
