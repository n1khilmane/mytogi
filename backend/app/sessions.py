"""Revocable sign-in sessions (security audit 2026-10-30).

- Access token: JWT {userId, sid, exp}, ACCESS_TOKEN_TTL_MINUTES. Every verifier also checks
  that session `sid` is active, so a revoked device is out at its next request.
- Refresh token: random, returned once, stored as SHA-256. Each use rotates it and slides the
  session expiry to SESSION_IDLE_DAYS from now (idle sessions die, active ones never need a
  re-login). Web keeps it in an HttpOnly cookie; the extension in chrome.storage.local."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

import structlog
from fastapi import HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AuthSession, RetiredRefreshToken, User

logger = structlog.get_logger()

CLIENTS = ("web", "extension")
RETIRED_TOKEN_KEEP = timedelta(days=30)  # how long a rotated-out token is still recognised as a replay


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(refresh_token: str) -> str:
    return hashlib.sha256(refresh_token.encode()).hexdigest()


def _unauthorized(detail: str = "Session expired") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def _access_token(session: AuthSession) -> str:
    from app.auth import create_access_token
    return create_access_token(
        str(session.userId), session_id=str(session.id),
        expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_TTL_MINUTES),
    )


def create_session(db: Session, user: User, client: str) -> Tuple[str, str]:
    """New session for `user`. Returns (access_token, refresh_token)."""
    assert client in CLIENTS
    refresh = secrets.token_urlsafe(32)
    session = AuthSession(
        userId=user.id, client=client, refreshTokenHash=_hash(refresh),
        expiresAt=_now() + timedelta(days=settings.SESSION_IDLE_DAYS),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return _access_token(session), refresh


REFRESH_GRACE = timedelta(seconds=30)


def _revoke_if_replayed(db: Session, token_hash: str) -> None:
    """Reuse detection (SEC-18). A refresh token that was already rotated, presented again
    outside REFRESH_GRACE, means a second holder exists (stolen copy or a replay): revoke the
    session it belonged to (the token family: every token of a session descends from one
    login), so the thief and the real client both have to sign in again."""
    retired = db.query(RetiredRefreshToken).filter(RetiredRefreshToken.tokenHash == token_hash).first()
    if retired is None:
        return
    n = db.query(AuthSession).filter(
        AuthSession.id == retired.sessionId, AuthSession.revokedAt.is_(None),
    ).update({"revokedAt": _now()}, synchronize_session=False)
    db.commit()
    if n:
        session = db.query(AuthSession).filter(AuthSession.id == retired.sessionId).first()
        logger.warning("refresh_token_reuse_detected", session_id=str(retired.sessionId),
                       user_id=str(session.userId) if session else None)


def session_id_for_token(db: Session, refresh_token: Optional[str]) -> Optional[str]:
    """Id of the live session this refresh token (current or just-rotated) belongs to, else None.
    Read-only: lets the route rate-limit per session before the token rotates."""
    if not refresh_token:
        return None
    h = _hash(refresh_token)
    row = db.query(AuthSession.id).filter(
        (AuthSession.refreshTokenHash == h) | (AuthSession.prevRefreshTokenHash == h),
        AuthSession.revokedAt.is_(None), AuthSession.expiresAt > _now(),
    ).first()
    return str(row[0]) if row else None


def refresh_session(
    db: Session, refresh_token: Optional[str], reissue: bool = False
) -> Tuple[User, str, Optional[str]]:
    """Rotate `refresh_token` atomically. Returns (user, access_token, new_refresh_token).

    `new_refresh_token` is None when the token was rotated by a parallel request moments ago
    (REFRESH_GRACE): the caller gets an access token and keeps the refresh token the other
    request already stored. With `reissue` (the extension, which has no cookie and only
    one renewal in flight) the grace case rotates again and returns the new token instead:
    a client that lost the first response would otherwise keep a stale token and be
    signed out once the grace ends. Anything else raises 401."""
    if not refresh_token:
        raise _unauthorized()
    old, now, new = _hash(refresh_token), _now(), secrets.token_urlsafe(32)
    row = db.execute(
        update(AuthSession)
        .where(AuthSession.refreshTokenHash == old, AuthSession.revokedAt.is_(None), AuthSession.expiresAt > now)
        .values(prevRefreshTokenHash=old, refreshTokenHash=_hash(new), rotatedAt=now, lastUsedAt=now,
                expiresAt=now + timedelta(days=settings.SESSION_IDLE_DAYS))
        .returning(AuthSession.id)
    ).first()
    if row is not None:
        # Remember the rotated-out token: presenting it again after the grace window is a replay.
        db.add(RetiredRefreshToken(tokenHash=old, sessionId=row[0]))
        db.query(RetiredRefreshToken).filter(
            RetiredRefreshToken.sessionId == row[0], RetiredRefreshToken.retiredAt < now - RETIRED_TOKEN_KEEP,
        ).delete(synchronize_session=False)
    db.commit()
    if row is None:
        new = None
        grace = (
            AuthSession.prevRefreshTokenHash == old, AuthSession.revokedAt.is_(None),
            AuthSession.expiresAt > now, AuthSession.rotatedAt >= now - REFRESH_GRACE,
        )
        if reissue:
            # prevRefreshTokenHash stays `old`, so a retry of this same request still lands here.
            fresh = secrets.token_urlsafe(32)
            row = db.execute(
                update(AuthSession).where(*grace)
                .values(refreshTokenHash=_hash(fresh), rotatedAt=now, lastUsedAt=now)
                .returning(AuthSession.id)
            ).first()
            db.commit()
            if row is not None:
                new = fresh
        else:
            row = db.query(AuthSession.id).filter(*grace).first()
        if row is None:
            _revoke_if_replayed(db, old)
            raise _unauthorized()
    session = db.query(AuthSession).filter(AuthSession.id == row[0]).one()
    user = db.query(User).filter(User.id == session.userId).first()
    if user is None:
        raise _unauthorized()
    return user, _access_token(session), new


def is_active(db: Session, session_id: Optional[str], user_id: str) -> bool:
    if not session_id:
        return False
    session = db.query(AuthSession).filter(
        AuthSession.id == session_id, AuthSession.userId == user_id,
    ).first()
    return session is not None and session.revokedAt is None and session.expiresAt > _now()


def revoke(db: Session, session_id: Optional[str]) -> None:
    if session_id:
        db.query(AuthSession).filter(
            AuthSession.id == session_id, AuthSession.revokedAt.is_(None),
        ).update({"revokedAt": _now()}, synchronize_session=False)
        db.commit()


def revoke_by_refresh_token(db: Session, refresh_token: Optional[str]) -> None:
    """Sign out with only the refresh token (the access token may already be expired)."""
    if refresh_token:
        h = _hash(refresh_token)
        db.query(AuthSession).filter(
            (AuthSession.refreshTokenHash == h) | (AuthSession.prevRefreshTokenHash == h),
            AuthSession.revokedAt.is_(None),
        ).update({"revokedAt": _now()}, synchronize_session=False)
        db.commit()


def prune(db: Session, keep_days: int = 7) -> int:
    """Delete sessions expired or revoked more than `keep_days` ago."""
    cutoff = _now() - timedelta(days=keep_days)
    n = db.query(AuthSession).filter(
        (AuthSession.expiresAt < cutoff) | (AuthSession.revokedAt < cutoff),
    ).delete(synchronize_session=False)
    db.commit()
    return n


def revoke_all(db: Session, user_id) -> int:
    n = db.query(AuthSession).filter(
        AuthSession.userId == user_id, AuthSession.revokedAt.is_(None),
    ).update({"revokedAt": _now()}, synchronize_session=False)
    db.commit()
    return n
