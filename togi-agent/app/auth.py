"""JWT verification matching Togi backend auth."""
import jwt
from jwt import PyJWTError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db

security = HTTPBearer()


def verify_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        return payload
    except PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )


def session_active(db: Session, payload: dict) -> bool:
    """Same rule as the backend (app/sessions.py): the JWT's session must be live.
    Session-less tokens predate sessions and pass only with ALLOW_LEGACY_TOKENS."""
    sid = payload.get("sid")
    if not sid:
        return settings.ALLOW_LEGACY_TOKENS
    row = db.execute(
        text('SELECT 1 FROM auth_sessions WHERE id = :sid AND "userId" = :uid '
             'AND "revokedAt" IS NULL AND "expiresAt" > now()'),
        {"sid": sid, "uid": payload.get("userId")},
    ).first()
    return row is not None


async def get_current_user_id(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> str:
    token = credentials.credentials
    payload = verify_token(token)
    user_id = payload.get("userId")
    if user_id is None or not session_active(db, payload):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )
    return user_id


async def get_auth_token(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> str:
    return credentials.credentials
