"""Socket.IO real-time event handling."""
import asyncio
import random

import jwt
import socketio
import structlog
from jwt import PyJWTError
from socketio.exceptions import ConnectionRefusedError

from app.config import settings
from app.database import SessionLocal
from app.models import User

logger = structlog.get_logger()

SOCKETIO_REDIS_CHANNEL = "togi:socketio"


def _build_client_manager():
    """Redis-backed client manager when ENABLE_SOCKETIO_REDIS_MANAGER, else None.

    None = python-socketio's default in-process manager (legacy: rooms and emits
    are local to one uvicorn worker). The Redis manager makes `emit_to_user` from
    any API worker — or a Celery process — reach every connected dashboard.
    Construction does not open a connection; the listener starts on first
    client connect, so Celery processes (no clients) only ever publish.
    """
    if not settings.ENABLE_SOCKETIO_REDIS_MANAGER:
        return None
    return socketio.AsyncRedisManager(settings.REDIS_URL, channel=SOCKETIO_REDIS_CHANNEL)


# Initialize Socket.IO server
sio = socketio.AsyncServer(
    async_mode="asgi",
    client_manager=_build_client_manager(),
    cors_allowed_origins=[settings.FRONTEND_URL],
    logger=True,
    engineio_logger=False,
)


@sio.event
async def connect(sid, environ, auth):
    """
    Handle Socket.IO connection with JWT authentication.

    Args:
        sid: Socket ID
        environ: WSGI environment
        auth: Authentication data containing token

    Returns:
        True to accept connection, False to reject
    """
    try:
        # Extract token from auth data
        token = auth.get("token") if auth else None

        # Also check authorization header
        if not token:
            auth_header = environ.get("HTTP_AUTHORIZATION", "")
            if auth_header.startswith("Bearer "):
                token = auth_header[7:]

        if not token:
            logger.warning("Socket.IO connection rejected: No token provided", sid=sid)
            raise ConnectionRefusedError("Authentication required")

        # Verify JWT token
        try:
            payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
            user_id = payload.get("userId")

            if not user_id:
                logger.warning("Socket.IO connection rejected: Invalid token payload", sid=sid)
                raise ConnectionRefusedError("Invalid token")
        except PyJWTError as e:
            logger.warning("Socket.IO connection rejected: Invalid token", sid=sid, error=str(e))
            raise ConnectionRefusedError("Invalid token")

        # Verify user exists in database
        db = SessionLocal()
        try:
            from app.auth import session_token_ok
            if not session_token_ok(db, payload):
                logger.warning("Socket.IO connection rejected: session inactive", sid=sid, user_id=user_id)
                raise ConnectionRefusedError("Invalid token")
            user = db.query(User).filter(User.id == user_id).first()
            if not user:
                logger.warning("Socket.IO connection rejected: User not found", sid=sid, user_id=user_id)
                raise ConnectionRefusedError("Invalid token")

            # Store user data in session
            async with sio.session(sid) as session:
                session["user_id"] = str(user.id)

            # Join user to their personal room for targeted broadcasts
            await sio.enter_room(sid, str(user.id))

            _watch_session(sid, str(user.id), payload.get("sid"))

            logger.info("Socket.IO user connected", sid=sid, user_id=str(user.id))
            return True

        finally:
            db.close()

    except ConnectionRefusedError:
        raise  # the client reads the message ("Invalid token") and renews its session
    except Exception as e:
        logger.error("Socket.IO connection error", sid=sid, error=str(e))
        return False


def _session_still_active(user_id: str, session_id: str) -> bool:
    from app.sessions import is_active
    db = SessionLocal()
    try:
        return is_active(db, session_id, user_id)
    finally:
        db.close()


_watchers: dict = {}


async def _revalidate_loop(sid: str, user_id: str, session_id: str) -> None:
    """Disconnect this socket once its auth session is revoked or expired (SEC-16). The
    handshake checks the session once; without this a revoked device would keep receiving
    its user's events until it chose to disconnect."""
    interval = settings.SOCKETIO_REVALIDATE_SECONDS
    while True:
        # Jitter: after an api restart every socket reconnects at once; spread the DB polls.
        await asyncio.sleep(interval * random.uniform(0.9, 1.1))
        try:
            active = await asyncio.to_thread(_session_still_active, user_id, session_id)
        except Exception as e:
            logger.error("Socket.IO revalidation error", sid=sid, user_id=user_id, error=str(e))
            continue  # a database blip must not drop everyone; the next tick retries
        if not active:
            logger.info("Socket.IO session revoked, disconnecting", sid=sid, user_id=user_id)
            await sio.disconnect(sid)
            return


def _watch_session(sid: str, user_id: str, session_id) -> None:
    """Start periodic revalidation for a connection. Session-less legacy tokens
    (ALLOW_LEGACY_TOKENS rollout) have nothing to revoke, so they are not watched."""
    if not session_id or settings.SOCKETIO_REVALIDATE_SECONDS <= 0:
        return
    _watchers[sid] = asyncio.get_running_loop().create_task(_revalidate_loop(sid, user_id, session_id))


def _unwatch_session(sid: str) -> None:
    task = _watchers.pop(sid, None)
    if task is not None and task is not asyncio.current_task():
        task.cancel()


@sio.event
async def disconnect(sid):
    """
    Handle Socket.IO disconnection.

    Args:
        sid: Socket ID
    """
    # First, outside the try: a failed session lookup must not leave the revalidation task
    # polling the DB for a socket that is gone.
    _unwatch_session(sid)
    try:
        async with sio.session(sid) as session:
            user_id = session.get("user_id")
        logger.info("Socket.IO user disconnected", sid=sid, user_id=user_id)

    except Exception as e:
        logger.error("Socket.IO disconnect error", sid=sid, error=type(e).__name__)


_manager_loop = None


def _bind_manager_to_current_loop() -> None:
    """Re-create the Redis manager's aioredis client when the running loop changes.

    Celery runs each task in its own `asyncio.run()` loop; a pooled aioredis
    connection created in loop A is unusable from loop B ("attached to a
    different loop" / closed loop) and every emit after the first task would
    fail. API processes have one long-lived loop, so this connects once.
    """
    global _manager_loop
    manager = sio.manager
    if not isinstance(manager, socketio.AsyncRedisManager):
        return
    loop = asyncio.get_running_loop()
    if _manager_loop is loop:
        return
    manager._redis_connect()  # fresh client + pubsub; nothing is opened until first use
    _manager_loop = loop


async def emit_to_user(user_id: str, event: str, data: dict):
    """
    Emit a Socket.IO event to a specific user's room.

    Args:
        user_id: User ID to emit to
        event: Event name
        data: Event data
    """
    try:
        _bind_manager_to_current_loop()
        await sio.emit(event, data, room=str(user_id))
        logger.debug("Socket.IO event emitted", socket_event=event, user_id=user_id)
    except Exception as e:
        logger.error("Socket.IO emit error", socket_event=event, user_id=user_id, error=str(e))


# Socket.IO event names (for reference)
# Task events
TASK_CREATED = "task:created"
TASK_UPDATED = "task:updated"
TASK_DELETED = "task:deleted"
TASKS_REORDERED = "tasks:reordered"
TASKS_IMPORTED = "tasks:imported"
TASK_ESCALATED = "task:escalated"

# Suggestion events
SUGGESTION_ACCEPTED = "suggestion:accepted"
SUGGESTION_DISMISSED = "suggestion:dismissed"
SUGGESTIONS_REORDERED = "suggestions:reordered"
SUGGESTIONS_REDETECTED = "suggestions:redetected"

# Commitment events (new pipeline)
COMMITMENT_DETECTED = "commitment:detected"
COMMITMENT_STATUS_CHANGED = "commitment:status_changed"
COMMITMENT_SCORED = "commitment:scored"
COMMITMENTS_REDETECTED = "commitments:redetected"

# Subtask events
SUBTASK_CREATED = "subtask:created"
SUBTASK_UPDATED = "subtask:updated"

# Integration events
EMAIL_SCANNED = "email:scanned"
MEETING_SCANNED = "meeting:scanned"
FOLLOWUPS_CHECKED = "followups:checked"

# Commitment architecture events
COMMITMENT_DETECTED = "commitment:detected"
COMMITMENT_SCORED = "commitment:scored"
COMMITMENT_STATUS_CHANGED = "commitment:status_changed"
CONTEXT_HEALTH_UPDATED = "context:health_updated"

# Completion Detection events (V1)
COMMITMENT_COMPLETED = "commitment:completed"
COMMITMENT_REOPENED = "commitment:reopened"
COMMITMENT_CONFIRM_PROMPTED = "commitment:confirm_prompted"

# Follow-up Execution events (Spec 5)
FOLLOWUP_DRAFT_GENERATED = "followup:draft_generated"
FOLLOWUP_SENT = "followup:sent"
FOLLOWUP_REJECTED = "followup:rejected"
FOLLOWUP_SUPERSEDED = "followup:superseded"
