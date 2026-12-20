"""JWT authentication utilities."""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User


def build_user_identity(user: User, db: Optional[Any] = None) -> Dict[str, Any]:
    """Build the User Identity dict consumed by detect_commitments (v2.2 Gate 2).

    Reads the dedicated columns added by migration 20260512_v22_detection_fixes
    with fallbacks so this works during the migration window: name_variations
    defaults to [first-name], organization_domains defaults to the user's own
    domain, email_aliases defaults to [].

    When `db` is supplied AND the user has uploaded an org chart, the chart's
    members are attached as `org_members` so detection's Gate 2 can identify
    colleagues by name. Self-row is filtered out by email match so we don't
    feed the prompt a row that contradicts primary_email.
    """
    primary_email = user.email or ""
    aliases: List[str] = list(user.emailAliases or [])
    display_name = (user.displayName or user.name or "").strip() or None
    variations: List[str] = list(user.nameVariations or [])
    if not variations and display_name:
        first = display_name.split()[0] if display_name.split() else display_name
        variations = [first]
    org_domains: List[str] = list(user.organizationDomains or [])
    if not org_domains and "@" in primary_email:
        org_domains = [primary_email.split("@", 1)[1].lower()]

    org_members: List[Dict[str, Any]] = []
    if db is not None:
        try:
            from app.models import UserOrgChart  # local import — avoids cycle
            chart = db.query(UserOrgChart).filter(UserOrgChart.userId == user.id).first()
            if chart and chart.members:
                self_emails = {primary_email.lower(), *(a.lower() for a in aliases)}
                for m in chart.members:
                    member_email = (m.get("email") or "").lower()
                    if member_email and member_email not in self_emails:
                        org_members.append(m)
        except Exception:
            # Detection is the hot path — never let chart lookup break it.
            org_members = []

    return {
        "primary_email": primary_email,
        "email_aliases": aliases,
        "display_name": display_name,
        "name_variations": variations,
        "organization_domains": org_domains,
        "org_members": org_members,
    }


def infer_identity_from_google(userinfo: Dict[str, Any], email: str) -> Dict[str, Any]:
    """Build a User Identity object from Google's userinfo response.

    Used at Google OAuth callback time to seed the new v2.2 identity columns.
    Produces conservative defaults: only the obviously-inferable values are
    populated. The user reviews and edits in Settings (or the Chrome extension
    onboarding step) before any of this hits the detection prompt.
    """
    display_name = (userinfo.get("name") or "").strip() or None
    given = (userinfo.get("given_name") or "").strip()
    family = (userinfo.get("family_name") or "").strip()

    variations: List[str] = []
    if given:
        variations.append(given)
        if len(given) > 1:
            variations.append(f"{given[0]}.")
    if family:
        variations.append(family)
    if display_name and display_name not in variations:
        variations.append(display_name)

    domain = email.split("@", 1)[1].lower() if "@" in email else ""

    return {
        "display_name": display_name,
        "name_variations": variations,
        "email_aliases": [],
        "organization_domains": [domain] if domain else [],
    }

# Password hashing: bcrypt directly (was passlib). Hashes are the same `$2b$12$...` format, so
# existing rows verify unchanged. bcrypt only reads the first 72 bytes; passlib truncated
# silently and bcrypt>=5 raises, so truncate here to keep both old hashes and long passwords valid.
BCRYPT_MAX_BYTES = 72


def _pw_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:BCRYPT_MAX_BYTES]

# HTTP Bearer scheme
security = HTTPBearer()


def hash_password(password: str) -> str:
    """
    Hash a password using bcrypt.

    Args:
        password: Plain text password

    Returns:
        Hashed password
    """
    return bcrypt.hashpw(_pw_bytes(password), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify a password against a hash.

    Args:
        plain_password: Plain text password
        hashed_password: Hashed password

    Returns:
        True if password matches, False otherwise
    """
    try:
        return bcrypt.checkpw(_pw_bytes(plain_password), hashed_password.encode())
    except ValueError:  # malformed stored hash
        return False


def normalize_email(email: Optional[str]) -> str:
    """Canonical account email: trimmed and lowercased. Every lookup and write uses it, so a
    case variant can never become a second account (or pass an email-based check)."""
    return (email or "").strip().lower()


def create_access_token(
    user_id: str, expires_delta: Optional[timedelta] = None, *, session_id: Optional[str] = None,
) -> str:
    """
    Create a JWT access token.

    Args:
        user_id: User ID to encode in token
        expires_delta: Optional token expiration time

    Returns:
        Encoded JWT token
    """
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        # Parse JWT_EXPIRES_IN (e.g., "7d" -> 7 days)
        expires_in = settings.JWT_EXPIRES_IN
        if expires_in.endswith("d"):
            days = int(expires_in[:-1])
            expire = datetime.utcnow() + timedelta(days=days)
        elif expires_in.endswith("h"):
            hours = int(expires_in[:-1])
            expire = datetime.utcnow() + timedelta(hours=hours)
        else:
            expire = datetime.utcnow() + timedelta(days=7)

    to_encode = {
        "userId": str(user_id),
        "exp": expire
    }
    if session_id:
        to_encode["sid"] = str(session_id)
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return encoded_jwt


def verify_token(token: str) -> dict:
    """
    Verify and decode a JWT token.

    Args:
        token: JWT token to verify

    Returns:
        Decoded token payload

    Raises:
        HTTPException: If token is invalid or expired
    """
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        return payload
    except PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token"
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """
    Get the current authenticated user from JWT token.

    Args:
        credentials: HTTP authorization credentials
        db: Database session

    Returns:
        Current user object

    Raises:
        HTTPException: If authentication fails
    """
    token = credentials.credentials

    try:
        payload = verify_token(token)
        user_id: str = payload.get("userId")

        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token"
            )
    except PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token"
        )

    if not session_token_ok(db, payload):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")

    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found"
        )

    return user


def session_token_ok(db, payload: dict) -> bool:
    """A verified JWT is usable only while the session it names is active (app/sessions.py).
    Session-less tokens predate sessions and are refused unless ALLOW_LEGACY_TOKENS."""
    from app.sessions import is_active
    sid = payload.get("sid")
    if not sid:
        return settings.ALLOW_LEGACY_TOKENS
    return is_active(db, sid, payload.get("userId"))


def user_email_addresses(user: User, db: Optional[Any] = None) -> Set[str]:
    """Every address the user sends from — primary + emailAliases — lowercased. The single
    source for "is this message from the user?" checks (sidebar outbound-WOO bypass, thread
    pickers), so send-as aliases are never treated as a counterparty."""
    ident = build_user_identity(user, db)
    return {
        a.strip().lower()
        for a in [ident["primary_email"], *ident["email_aliases"]]
        if a and a.strip()
    }


def is_user_address(value: Optional[str], addresses: Set[str]) -> bool:
    """True when a From/To header value ('Name <a@b.c>' or bare) is one of the user's addresses."""
    from app.utils import extract_email_address
    return bool(value) and extract_email_address(value) in addresses
