"""Authentication routes."""
import hmac
import os
import secrets
from functools import lru_cache
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from sqlalchemy.orm import Session

# Google may silently add scopes (e.g. openid) to the token response.
# This tells oauthlib to warn instead of raising on the mismatch.
os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
import structlog
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, StreamingResponse
from jwt import PyJWTError
from limits import parse
from pydantic import BaseModel
from slowapi.util import get_remote_address
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.auth import (
    get_current_user,
    hash_password,
    normalize_email,
    verify_password,
    verify_token,
)
from app.config import settings
from app.database import SessionLocal, get_db
from app.email_verification import consume_token, issue_token, send_verification_email
from app.models import AuthSession, User
from app.ratelimit import AUTH_LIMIT, REFRESH_INVALID_IP_LIMIT, REFRESH_LIMIT, limiter
from app.schemas import (
    AuthResponse,
    DeleteAccountRequest,
    GoogleAuthUrlResponse,
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    UpdateMeRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.services import account as account_svc
from app.services.mailer import smtp_configured
from app.sessions import (
    create_session,
    refresh_session,
    revoke,
    revoke_all,
    revoke_by_refresh_token,
    session_id_for_token,
)

logger = structlog.get_logger()
router = APIRouter()

# Google OAuth configuration
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",   # Needed to create drafts
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return hash_password("not-a-real-password")


@router.post("/register", response_model=RegisterResponse)
@limiter.limit(AUTH_LIMIT)
async def register(
    request: Request,
    response: Response,
    user_data: RegisterRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Register a password account. Never signs the caller in: the response is the same for a
    new and an already-registered email (no account enumeration). The new user gets a
    verification link by email (when SMTP is configured) and signs in via /login; with
    REQUIRE_EMAIL_VERIFICATION on, login waits for the link.

    Raises 422 on a weak password (RegisterRequest runs the password policy).
    """
    email = normalize_email(user_data.email)
    password_hash = hash_password(user_data.password)  # hashed on both paths: same work either way
    existing_user = db.query(User).filter(func.lower(User.email) == email).first()
    created = None
    if not existing_user:
        created = User(email=email, name=user_data.name, passwordHash=password_hash, role=user_data.role)
        db.add(created)
        try:
            db.commit()
        except IntegrityError:  # lost a race with a parallel registration of the same email
            db.rollback()
            created = None
    if created is not None:
        db.refresh(created)
        logger.info("User registered", user_id=str(created.id))
        if smtp_configured():
            background_tasks.add_task(send_verification_email, created.email, issue_token(db, created))
    else:
        logger.info("register_existing_email")
    return RegisterResponse(verificationRequired=settings.REQUIRE_EMAIL_VERIFICATION)


@router.post("/login", response_model=AuthResponse)
@limiter.limit(AUTH_LIMIT)
async def login(
    request: Request,
    response: Response,
    credentials: LoginRequest,
    db: Session = Depends(get_db)
):
    """
    Login with email and password.

    Unknown email, no password (Google-only account) and wrong password all return the same
    401. A correct password on an unverified account gets 403 `email_not_verified` while
    REQUIRE_EMAIL_VERIFICATION is on (the caller proved the password, so nothing leaks).

    Raises:
        HTTPException: If credentials are invalid
    """
    user = db.query(User).filter(func.lower(User.email) == normalize_email(credentials.email)).first()

    # Always run one bcrypt verify so response time does not reveal whether the email exists.
    password_ok = verify_password(credentials.password, user.passwordHash if user and user.passwordHash else _dummy_password_hash())
    if not user or not user.passwordHash or not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials"
        )

    if settings.REQUIRE_EMAIL_VERIFICATION and user.emailVerifiedAt is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="email_not_verified")

    # Create JWT token
    token = _start_web_session(db, user, response)

    logger.info("User logged in", user_id=str(user.id))

    return AuthResponse(
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            role=user.role,
            createdAt=user.createdAt,
            hasGoogleConnected=user.googleAccessToken is not None,
            waitingOnDefaultDueDays=user.waitingOnDefaultDueDays,
            dailyCapacityHours=user.dailyCapacityHours,
            promptCaptureOptIn=user.promptCaptureOptIn,
        ),
        token=token
    )


@router.post("/verify-email")
@limiter.limit(AUTH_LIMIT)
async def verify_email(request: Request, body: VerifyEmailRequest, db: Session = Depends(get_db)):
    """Redeem the emailed link's token (POST, so mail scanners that prefetch the link cannot
    burn it). Same 400 for unknown, used and expired tokens."""
    if consume_token(db, body.token) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired link")
    return {"status": "ok"}


@router.post("/resend-verification")
@limiter.limit(AUTH_LIMIT)
async def resend_verification(
    request: Request,
    body: ResendVerificationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """New verification link for an unverified password account. Always the same response."""
    user = db.query(User).filter(func.lower(User.email) == normalize_email(body.email)).first()
    if user and user.passwordHash and user.emailVerifiedAt is None and smtp_configured():
        background_tasks.add_task(send_verification_email, user.email, issue_token(db, user))
    return {"status": "ok"}


# --- Sessions (app/sessions.py) ----------------------------------------------------------
REFRESH_COOKIE = "togi_refresh"
REFRESH_COOKIE_PATH = "/api/auth"


def _set_refresh_cookie(response: Response, refresh: str) -> None:
    """Web refresh token: HttpOnly (no script can read it), SameSite=Strict (never sent on
    cross-site requests), scoped to the auth routes."""
    response.set_cookie(
        REFRESH_COOKIE, refresh, max_age=settings.SESSION_IDLE_DAYS * 86400,
        path=REFRESH_COOKIE_PATH, httponly=True, samesite="strict",
        secure=settings.FRONTEND_URL.startswith("https://"),
    )


def _start_web_session(db: Session, user: User, response: Response) -> str:
    access, refresh = create_session(db, user, "web")
    _set_refresh_cookie(response, refresh)
    return access


class RefreshRequest(BaseModel):
    refreshToken: Optional[str] = None  # extension; the web app sends the cookie instead


class RefreshResponse(BaseModel):
    token: str
    refreshToken: Optional[str] = None


def _refresh_rate_check(request: Request, session_id: Optional[str]) -> None:
    """Refresh budget per session id (resolved from the token before it rotates: the cookie
    value itself changes on every refresh, and an office behind one IP must not share one
    budget). A token that names no live session only has the IP bucket, a backstop against
    guessing. Raises 429; fails open if the limiter store is down."""
    if not limiter.enabled:
        return
    if session_id:
        item, key = parse(REFRESH_LIMIT), f"refresh:{session_id}"
    else:
        item, key = parse(REFRESH_INVALID_IP_LIMIT), f"refresh-invalid:{get_remote_address(request)}"
    try:
        allowed = limiter._limiter.hit(item, "togi:rl", key)
    except Exception as e:
        logger.warning("refresh_ratelimit_unavailable", error=str(e))
        return
    if not allowed:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many refresh requests")


@router.post("/refresh", response_model=RefreshResponse, response_model_exclude_none=True)
async def refresh(
    request: Request,
    response: Response,
    body: Optional[RefreshRequest] = None,
    db: Session = Depends(get_db),
):
    """New access token for a live session. The refresh token rotates on every use."""
    if body and body.refreshToken:
        _refresh_rate_check(request, session_id_for_token(db, body.refreshToken))
        _, access, new_refresh = refresh_session(db, body.refreshToken, reissue=True)
        return RefreshResponse(token=access, refreshToken=new_refresh)
    cookie = request.cookies.get(REFRESH_COOKIE)
    _refresh_rate_check(request, session_id_for_token(db, cookie))
    _, access, new_refresh = refresh_session(db, cookie)
    if new_refresh:  # None: a parallel tab already rotated it and set the cookie
        _set_refresh_cookie(response, new_refresh)
    return RefreshResponse(token=access)


def _token_session_id(request: Request) -> Optional[str]:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    try:
        return verify_token(header[7:]).get("sid")
    except HTTPException:
        return None


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    body: Optional[RefreshRequest] = None,
    db: Session = Depends(get_db),
):
    """Sign this device out: revoke its session and drop the web refresh cookie. Works with
    an expired access token: the session is also found by its refresh token (web cookie or
    extension body), so a stale tab's logout still revokes."""
    revoke(db, _token_session_id(request))
    revoke_by_refresh_token(db, request.cookies.get(REFRESH_COOKIE))
    revoke_by_refresh_token(db, body.refreshToken if body else None)
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return resp


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Sign out everywhere: every web and extension session of this user."""
    n = revoke_all(db, current_user.id)
    logger.info("sessions_revoked_all", user_id=str(current_user.id), count=n)
    from app.realtime import sio
    await sio.close_room(str(current_user.id))  # open sockets stop receiving this user's events
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return resp


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_user),
):
    """Get current authenticated user info."""
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        name=current_user.name,
        role=current_user.role,
        createdAt=current_user.createdAt,
        hasGoogleConnected=current_user.googleAccessToken is not None,
        hasPassword=current_user.passwordHash is not None,
        waitingOnDefaultDueDays=current_user.waitingOnDefaultDueDays,
        dailyCapacityHours=current_user.dailyCapacityHours,
        promptCaptureOptIn=current_user.promptCaptureOptIn,
    )


@router.patch("/me", response_model=UserResponse)
async def update_me(
    payload: UpdateMeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update editable per-user settings; only fields present in the body change.
    waitingOnDefaultDueDays: NULL=unset→7, 0=off, N>0=N days; negatives clamp to 0 (off).
    dailyCapacityHours: NULL=default 6, else clamped to 1-16.
    promptCaptureOptIn (SEC-6): bool; null is ignored."""
    sent = payload.model_fields_set
    if "waitingOnDefaultDueDays" in sent:
        val = payload.waitingOnDefaultDueDays
        if val is not None and val < 0:
            val = 0
        current_user.waitingOnDefaultDueDays = val
    if "dailyCapacityHours" in sent:
        cap = payload.dailyCapacityHours
        current_user.dailyCapacityHours = None if cap is None else max(1, min(16, cap))
    if payload.promptCaptureOptIn is not None:
        current_user.promptCaptureOptIn = payload.promptCaptureOptIn
    db.commit()
    db.refresh(current_user)
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        name=current_user.name,
        role=current_user.role,
        createdAt=current_user.createdAt,
        hasGoogleConnected=current_user.googleAccessToken is not None,
        hasPassword=current_user.passwordHash is not None,
        waitingOnDefaultDueDays=current_user.waitingOnDefaultDueDays,
        dailyCapacityHours=current_user.dailyCapacityHours,
        promptCaptureOptIn=current_user.promptCaptureOptIn,
    )


@router.get("/me/export")
async def export_me(current_user: User = Depends(get_current_user)):
    """Download the user's account data as JSON (profile without credentials, commitments,
    tasks, contacts, contexts, drafts). Not everything we hold: the body's `notIncluded`
    lists what is left out (decision 006). Streamed in batches."""
    logger.info("account_export", user_hash=account_svc.user_hash(current_user.id))
    return StreamingResponse(
        account_svc.iter_export(SessionLocal, current_user.id),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="togi-export.json"'},
    )


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(AUTH_LIMIT)
async def delete_me(
    request: Request,
    body: DeleteAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Erase the account and every row it owns (GDPR/CCPA). Re-auth: current password, or for
    Google-only accounts the typed phrase plus a recent sign-in. Revokes the Google grant
    (best effort), deletes all data and sessions in one transaction, logs a PII-free event."""
    sid = _token_session_id(request)
    session = db.query(AuthSession).filter(AuthSession.id == sid).first() if sid else None
    reason = account_svc.check_reauth(current_user, body.password, body.confirm,
                                      session.createdAt if session else None)
    if reason:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
    uid, uhash = str(current_user.id), account_svc.user_hash(current_user.id)
    await run_in_threadpool(account_svc.revoke_google_token, current_user)
    try:
        deleted, storage_keys = account_svc.delete_user_data(db, current_user)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("account_delete_failed", user_hash=uhash)
        raise
    account_svc.delete_attachment_files(storage_keys)
    logger.info("account_deleted", user_hash=uhash, tables=len(deleted), rows=sum(deleted.values()))
    from app.realtime import sio
    await sio.close_room(uid)
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return resp


OAUTH_STATE_PURPOSE = "google_oauth"
OAUTH_STATE_TTL = timedelta(minutes=10)
# The nonce cookie binds the Google round trip to the browser that started it (login CSRF):
# a state value replayed in another browser has no matching cookie. Scoped to the callback.
# Requires the API to be same-site with the web app (prod: nginx serves /api on the app
# host) and GOOGLE_REDIRECT_URI on that host at /api/auth/google/callback. A separate API
# domain would drop the cookie and every Google sign-in would fail with google_state_invalid.
OAUTH_NONCE_COOKIE = "togi_oauth_nonce"
OAUTH_NONCE_PATH = "/api/auth/google"


def _make_oauth_state(nonce: str, link_user_id: Optional[str], ext_redirect: Optional[str] = None) -> str:
    """Signed OAuth `state`. An authenticated "connect Google" adds `linkUserId` (not
    `userId`, so the state is never accepted as an access token); the extension sign-in
    adds `extRedirect` (its chrome.identity redirect URL)."""
    claims = {"purpose": OAUTH_STATE_PURPOSE, "nonce": nonce,
              "exp": datetime.now(timezone.utc) + OAUTH_STATE_TTL}
    if link_user_id:
        claims["linkUserId"] = str(link_user_id)
    if ext_redirect:
        claims["extRedirect"] = ext_redirect
    return jwt.encode(claims, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def _read_oauth_state(state: Optional[str], cookie_nonce: Optional[str]) -> Optional[dict]:
    """The state's claims, or None. Valid only when the state is ours, unexpired, and its
    nonce matches this browser's cookie."""
    if not state or not cookie_nonce:
        return None
    try:
        payload = jwt.decode(state, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except PyJWTError:
        return None
    nonce = payload.get("nonce")
    if payload.get("purpose") != OAUTH_STATE_PURPOSE or not isinstance(nonce, str):
        return None
    if not hmac.compare_digest(nonce, cookie_nonce):
        return None
    return payload


def _optional_user_id(request: Request, db: Session) -> Optional[str]:
    """Caller's user id when a valid Bearer token is present, else None (anonymous sign-in)."""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    try:
        user_id = verify_token(header[7:]).get("userId")
    except HTTPException:
        return None
    if user_id and db.query(User).filter(User.id == user_id).first():
        return user_id
    return None


def _auth_error_redirect(code: str) -> RedirectResponse:
    return RedirectResponse(url=f"{settings.FRONTEND_URL}/login?error={code}")


@router.get("/google", response_model=GoogleAuthUrlResponse)
async def get_google_auth_url(request: Request, response: Response, db: Session = Depends(get_db)):
    """
    Get Google OAuth authorization URL.

    The URL carries a signed state bound to a nonce cookie set here. Called with a Bearer
    token (Settings → Connect Google), the state also names that account so the callback
    attaches Google to exactly it. Without one it is a plain Google sign-in.
    """
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
            }
        },
        scopes=SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
    )

    # Disable PKCE. Newer google-auth-oauthlib auto-adds a code_challenge to this auth
    # URL, but our stateless callback builds a fresh Flow and can't supply the matching
    # code_verifier → Google rejects the token exchange with "Missing code verifier".
    # This is a confidential web client (has client_secret), so PKCE is optional.
    # (Setting the attr is a no-op on older versions that don't support PKCE.)
    flow.autogenerate_code_verifier = False

    nonce = secrets.token_urlsafe(24)
    authorization_url, _ = flow.authorization_url(
        access_type="offline",
        prompt="consent",
        state=_make_oauth_state(nonce, _optional_user_id(request, db)),
    )
    response.set_cookie(
        OAUTH_NONCE_COOKIE, nonce, max_age=int(OAUTH_STATE_TTL.total_seconds()),
        path=OAUTH_NONCE_PATH, httponly=True, samesite="lax",
        secure=settings.FRONTEND_URL.startswith("https://"),
    )

    return GoogleAuthUrlResponse(url=authorization_url)


@router.get("/google/callback")
async def google_callback(
    request: Request, code: str, state: Optional[str] = None, db: Session = Depends(get_db)
):
    """
    Handle Google OAuth callback.

    The state must match the nonce cookie of the browser that started the flow (login
    CSRF); the cookie is single use. The JWT goes to the web app in the URL fragment, which
    is never sent to a server or logged.
    """
    claims = _read_oauth_state(state, request.cookies.get(OAUTH_NONCE_COOKIE))
    ext_redirect = (claims or {}).get("extRedirect")
    if claims and ext_redirect and _extension_redirect_allowed(ext_redirect):
        resp = await _complete_extension_sign_in(code, ext_redirect, db)
    elif claims and not ext_redirect:
        resp = await _complete_google_sign_in(code, claims.get("linkUserId"), db)
    else:
        resp = _auth_error_redirect("google_state_invalid")
    resp.delete_cookie(OAUTH_NONCE_COOKIE, path=OAUTH_NONCE_PATH)
    return resp


# --- Chrome extension sign-in (chrome.identity.launchWebAuthFlow) -------------------------
# Sign-in only: the account must already exist with Gmail connected (owner decision). Asks
# Google for identity scopes only, so it can never replace the stored Gmail token, and
# returns a revocable extension session (app/sessions.py) instead of a pasted JWT.
EXTENSION_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


def _google_flow(scopes: list) -> Flow:
    return Flow.from_client_config(
        {
            "web": {
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
            }
        },
        scopes=scopes,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
    )


def _extension_redirect_allowed(uri: str) -> bool:
    """Only https://<allowlisted extension id>.chromiumapp.org/ (chrome.identity.getRedirectURL()):
    that URL is delivered to the extension itself and never loaded over the network."""
    return any(uri == f"https://{ext_id}.chromiumapp.org/" for ext_id in settings.extension_ids)


@router.get("/extension/start")
async def extension_sign_in_start(redirect_uri: str):
    """Entry point opened by launchWebAuthFlow. Same nonce-bound state as the web flow; the
    whole round trip runs in the auth window, so the nonce cookie set here comes back."""
    if not _extension_redirect_allowed(redirect_uri):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown extension")
    flow = _google_flow(EXTENSION_SCOPES)
    flow.autogenerate_code_verifier = False
    nonce = secrets.token_urlsafe(24)
    url, _ = flow.authorization_url(
        prompt="select_account",
        state=_make_oauth_state(nonce, None, ext_redirect=redirect_uri),
    )
    resp = RedirectResponse(url=url)
    resp.set_cookie(
        OAUTH_NONCE_COOKIE, nonce, max_age=int(OAUTH_STATE_TTL.total_seconds()),
        path=OAUTH_NONCE_PATH, httponly=True, samesite="lax",
        secure=settings.FRONTEND_URL.startswith("https://"),
    )
    return resp


def _extension_redirect(ext_redirect: str, **fragment: str) -> RedirectResponse:
    return RedirectResponse(url=f"{ext_redirect}#{urlencode(fragment)}")


async def _complete_extension_sign_in(code: str, ext_redirect: str, db: Session) -> RedirectResponse:
    try:
        flow = _google_flow(EXTENSION_SCOPES)
        flow.fetch_token(code=code)
        user_info = build("oauth2", "v2", credentials=flow.credentials).userinfo().get().execute()
    except Exception as e:
        logger.error("extension_oauth_error", error=str(e))
        return _extension_redirect(ext_redirect, error="google_failed")
    if user_info.get("verified_email") is not True:
        return _extension_redirect(ext_redirect, error="google_email_unverified")
    email = normalize_email(user_info.get("email"))
    user = db.query(User).filter(func.lower(User.email) == email).first() if email else None
    if user is None or not user.googleRefreshToken:
        return _extension_redirect(ext_redirect, error="signup_required")
    access, refresh = create_session(db, user, "extension")
    logger.info("extension_signed_in", user_id=str(user.id))
    return _extension_redirect(ext_redirect, token=access, refreshToken=refresh)


async def _complete_google_sign_in(code: str, link_user_id: Optional[str], db: Session) -> RedirectResponse:
    """
    Identity rules (security audit): the Google email must be verified; a link state
    attaches Google only to that authenticated account and only for the same email; an
    anonymous sign-in never attaches to a password account that was not already linked.
    Rule violations redirect to /login?error=<code> instead of issuing a token.
    """
    try:
        # Exchange authorization code for tokens
        flow = Flow.from_client_config(
            {
                "web": {
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": [settings.GOOGLE_REDIRECT_URI],
                }
            },
            scopes=SCOPES,
            redirect_uri=settings.GOOGLE_REDIRECT_URI,
        )

        flow.fetch_token(code=code)
        credentials = flow.credentials

        # Get user info from Google
        oauth2_service = build("oauth2", "v2", credentials=credentials)
        user_info = oauth2_service.userinfo().get().execute()

        email = normalize_email(user_info.get("email"))
        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email not found"
            )
        if user_info.get("verified_email") is not True:
            return _auth_error_redirect("google_email_unverified")

        if link_user_id:
            user = db.query(User).filter(User.id == link_user_id).first()
            if not user:
                return _auth_error_redirect("google_link_expired")
            if normalize_email(user.email) != email:
                return _auth_error_redirect("google_account_mismatch")
        else:
            user = db.query(User).filter(func.lower(User.email) == email).first()
            # A password account that never connected Google: registration never proved
            # the address, Google just did. The mailbox owner wins: drop the password so
            # whoever registered it first loses access, then link.
            if user and user.passwordHash and not user.googleLinkedAt:
                user.passwordHash = None
                # Settings the squatter could set while holding the account must not carry
                # over: a planted HubSpot key receives the owner's CRM notes, planted
                # aliases/domains steer detection. Identity is re-seeded from Google below.
                user.hubspotApiKey = None
                user.hubspotPortalId = None
                user.displayName = None
                user.nameVariations = None
                user.emailAliases = None
                user.organizationDomains = None
                revoke_all(db, user.id)  # and every session the squatter opened
                logger.warning("google_claimed_unverified_password_account", user_id=str(user.id))

        from app.auth import infer_identity_from_google
        identity = infer_identity_from_google(user_info, email)

        if not user:
            user = User(
                email=email,
                name=user_info.get("name"),
                googleAccessToken=credentials.token,
                googleRefreshToken=credentials.refresh_token,
                googleTokenExpiry=credentials.expiry,
                googleLinkedAt=datetime.now(timezone.utc),
                emailVerifiedAt=datetime.now(timezone.utc),
                displayName=identity["display_name"],
                nameVariations=identity["name_variations"],
                emailAliases=identity["email_aliases"],
                organizationDomains=identity["organization_domains"],
            )
            db.add(user)
        else:
            user.googleAccessToken = credentials.token
            user.googleRefreshToken = credentials.refresh_token
            user.googleTokenExpiry = credentials.expiry
            if user.googleLinkedAt is None:
                user.googleLinkedAt = datetime.now(timezone.utc)
            if user.emailVerifiedAt is None:
                user.emailVerifiedAt = datetime.now(timezone.utc)  # Google verified this address
            # Only seed identity on the first OAuth — never overwrite user edits.
            if user.displayName is None:
                user.displayName = identity["display_name"]
            if user.nameVariations is None:
                user.nameVariations = identity["name_variations"]
            if user.emailAliases is None:
                user.emailAliases = identity["email_aliases"]
            if user.organizationDomains is None:
                user.organizationDomains = identity["organization_domains"]

        # v2.2 detection fixes: enqueue Sent-folder backfill on first connect.
        needs_backfill = user.sentBackfillStatus is None
        if needs_backfill:
            user.sentBackfillStatus = "pending"

        db.commit()
        db.refresh(user)

        if needs_backfill:
            try:
                from app.jobs.tasks import backfill_sent_history_task
                backfill_sent_history_task.delay(str(user.id))
            except Exception as e:
                # Celery may be down in dev — log and continue; user can still log in.
                logger.warning("backfill_enqueue_failed", user_id=str(user.id), error=str(e))

        # Create JWT token
        redirect = RedirectResponse(url=f"{settings.FRONTEND_URL}/auth/callback")
        token = _start_web_session(db, user, redirect)

        logger.info("User authenticated via Google OAuth", user_id=str(user.id))

        # Redirect to frontend with token
        redirect.headers["location"] = f"{settings.FRONTEND_URL}/auth/callback#token={token}"
        return redirect

    except Exception as e:
        logger.error("Google OAuth error", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="OAuth authentication failed"
        )
