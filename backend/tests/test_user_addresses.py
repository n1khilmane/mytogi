"""Pure tests for the user-address helpers behind the outbound-WOO sidebar bypass."""
from types import SimpleNamespace

from app.auth import is_user_address, user_email_addresses
from app.utils import extract_email_address


def test_extract_email_address_handles_header_and_bare_forms():
    assert extract_email_address("Nikhil Mane <Nikhil@Example.org>") == "nikhil@example.org"
    assert extract_email_address("  a@b.c ") == "a@b.c"
    assert extract_email_address("") == ""


def test_user_email_addresses_includes_aliases_lowercased():
    user = SimpleNamespace(
        email="Alex@Acme.com", emailAliases=["Sales@acme.com", " "], displayName="Alex Rivera",
        name="Alex Rivera", nameVariations=None, organizationDomains=None, id=1,
    )
    addrs = user_email_addresses(user)
    assert addrs == {"alex@acme.com", "sales@acme.com"}
    assert is_user_address("Alex Rivera <ALEX@acme.com>", addrs)
    assert is_user_address("sales@acme.com", addrs)
    assert not is_user_address("Ana <ana@acme.com>", addrs)
    assert not is_user_address(None, addrs)
