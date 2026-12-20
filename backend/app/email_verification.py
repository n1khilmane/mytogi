"""Email verification for password accounts (SEC-10). A single-use token is emailed as a
dashboard link; only its SHA-256 is stored, with an expiry. Google sign-in already proves
the address, so it marks the user verified directly."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import EmailVerificationToken, User
from app.services.mailer import send_email

logger = structlog.get_logger()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(db: Session, user: User) -> str:
    """New verification token for `user` (older unused ones stay valid until they expire)."""
    raw = secrets.token_urlsafe(32)
    db.add(EmailVerificationToken(
        userId=user.id, tokenHash=_hash(raw),
        expiresAt=datetime.now(timezone.utc) + timedelta(hours=settings.EMAIL_VERIFICATION_TTL_HOURS),
    ))
    db.commit()
    return raw


def send_verification_email(to: str, raw_token: str) -> None:
    """Background task: the link lands on the dashboard page, which POSTs the token."""
    link = f"{settings.FRONTEND_URL}/verify-email?token={raw_token}"
    send_email(
        to, "Verify your email for Togi",
        f"Confirm your email address to finish setting up your Togi account:\n\n{link}\n\n"
        f"The link expires in {settings.EMAIL_VERIFICATION_TTL_HOURS} hours. "
        "If you did not create a Togi account, ignore this email.\n",
    )


def consume_token(db: Session, raw_token: str) -> Optional[User]:
    """Mark the token's user verified. None when the token is unknown, used or expired."""
    now = datetime.now(timezone.utc)
    row = db.query(EmailVerificationToken).filter(
        EmailVerificationToken.tokenHash == _hash(raw_token),
        EmailVerificationToken.usedAt.is_(None), EmailVerificationToken.expiresAt > now,
    ).first()
    if row is None:
        return None
    user = db.query(User).filter(User.id == row.userId).first()
    if user is None:
        return None
    row.usedAt = now
    if user.emailVerifiedAt is None:
        user.emailVerifiedAt = now
    db.commit()
    logger.info("email_verified", user_id=str(user.id))
    return user
