"""Password policy for password sign-up (SEC-10): minimum length plus a common-password blocklist.

The blocklist is `app/data/common_passwords.txt` (lowercase, one per line, `#` comments). A
password is refused when it, or it with trailing digits/symbols removed ("password1234!" ->
"password"), is on the list."""
import re
from functools import lru_cache
from pathlib import Path

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128  # bounds the request body; bcrypt only reads 72 bytes anyway
_BLOCKLIST_FILE = Path(__file__).parent / "data" / "common_passwords.txt"
_TRAILING = re.compile(r"[\d\W_]+$")


@lru_cache(maxsize=1)
def _blocklist() -> frozenset:
    lines = _BLOCKLIST_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def is_common_password(password: str) -> bool:
    p = password.strip().lower()
    return p in _blocklist() or _TRAILING.sub("", p) in _blocklist()


def validate_password(password: str) -> str:
    """Return the password, or raise ValueError with a user-facing reason."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters")
    if "\x00" in password:
        raise ValueError("Password must not contain a NUL character")
    if is_common_password(password):
        raise ValueError("That password is too common. Choose a less guessable one")
    return password
