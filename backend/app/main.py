"""Main FastAPI application."""
from datetime import datetime

import socketio
import structlog
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.config import settings
from app.database import init_db
from app.ratelimit import limiter
from app.realtime import sio
from app.routes import (
    accounts,
    analytics,
    architecture,
    auth,
    cadence,
    calibration,
    commitments,
    contexts,
    counterparty_closure,
    counterparty_dashboard,
    counterparty_followup,
    csp,
    drafts,
    feedback,
    gmail,
    health,
    integrations,
    orgchart,
    profile,
    recaps,
    suggestions,
    task_backing,
    tasks,
    ui_events,
)
from app.utils import mask_emails  # noqa: F401  (importing app.utils configures structlog with the email mask)

logger = structlog.get_logger()

# Sentry is intentionally NOT initialised (SEC-22): nothing calls the Sentry SDK's init, so
# SENTRY_DSN in the environment does nothing. Before adding it here (and in
# app/jobs/celery_app.py, togi-agent and the dashboard), it MUST be configured with:
#   - send_default_pii=False
#   - include_local_variables=False (frame locals can hold email bodies)
#   - before_send/before_breadcrumb that drop request bodies and mask email addresses
#     in messages, extras and breadcrumbs
# then add Sentry to the subprocessor list. Until then leave SENTRY_DSN unset.

# Initialize FastAPI app
app = FastAPI(
    title="Togi Backend API",
    description="Python backend for Togi task management",
    version="1.0.0",
    docs_url="/api/docs" if settings.ENVIRONMENT == "development" else None,
    redoc_url="/api/redoc" if settings.ENVIRONMENT == "development" else None,
)

# Add rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
if settings.RATE_LIMIT_DEFAULT:
    # Enforces settings.RATE_LIMIT_DEFAULT on every route that has no explicit
    # @limiter.limit (decorated routes keep their own limit). Off when empty.
    app.add_middleware(SlowAPIMiddleware)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Security headers middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)

    # Security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "img-src 'self' data: https:;"
    )

    return response


# Request logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log all requests with timing."""
    start_time = datetime.utcnow()

    response = await call_next(request)

    duration = (datetime.utcnow() - start_time).total_seconds() * 1000

    logger.info(
        "HTTP request",
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        duration_ms=round(duration, 2)
    )

    return response


# Include routers
app.include_router(health.router, tags=["Health"])  # No prefix - health checks at root level
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(csp.router, prefix="/api", tags=["Security"])  # SEC-14 CSP reports, no auth
app.include_router(tasks.router, prefix="/api/tasks", tags=["Tasks"])
app.include_router(task_backing.router, prefix="/api/tasks", tags=["Tasks"])
app.include_router(suggestions.router, prefix="/api/suggestions", tags=["Suggestions"])
app.include_router(recaps.router, prefix="/api/recaps", tags=["Recaps"])
app.include_router(ui_events.router, prefix="/api/telemetry", tags=["Telemetry"])
app.include_router(gmail.router, prefix="/api/gmail", tags=["Gmail"])
app.include_router(integrations.router, prefix="/api/integrations", tags=["Integrations"])
# Commitment architecture routes
app.include_router(commitments.router, prefix="/api/commitments", tags=["Commitments"])
app.include_router(contexts.router, prefix="/api/contexts", tags=["Contexts"])
app.include_router(accounts.router, prefix="/api/accounts", tags=["Accounts"])
app.include_router(profile.router, prefix="/api/profile", tags=["Profile"])
app.include_router(feedback.router, prefix="/api/feedback", tags=["Feedback"])
app.include_router(drafts.router, prefix="/api/drafts", tags=["Drafts"])
app.include_router(orgchart.router, prefix="/api/orgchart", tags=["Org Chart"])
# Project Architecture read API — 404s unless ARCHITECTURE_API_ENABLED.
app.include_router(architecture.router, prefix="/api/architecture", tags=["Architecture"])
# Analytics page API (UI v4) — 404s unless ANALYTICS_API_ENABLED.
app.include_router(analytics.router, prefix="/api/analytics", tags=["Analytics"])
# Counterparty Commitment Prioritization (Spec B v8) + Review Queue (Spec A)
app.include_router(
    counterparty_dashboard.router,
    prefix="/api/counterparty-dashboard",
    tags=["Counterparty Dashboard"],
)
# Counterparty Commitment Completion Detection (Spec 4) — closure surfaces + actions
app.include_router(
    counterparty_closure.router,
    prefix="/api/counterparty-closure",
    tags=["Counterparty Closure"],
)
# Follow-up Execution (Spec 5) — draft surfaces + actions
app.include_router(
    counterparty_followup.router,
    prefix="/api/counterparty-followup",
    tags=["Counterparty Follow-up"],
)
app.include_router(cadence.router, prefix="/api/cadence-defaults", tags=["Cadence Defaults"])
app.include_router(calibration.router, prefix="/api/calibration", tags=["Calibration"])


# 404 handler
@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    """Handle 404 errors."""
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"error": "Route not found"}
    )


# Global error handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handle all unhandled exceptions."""
    logger.error(
        "Unhandled exception",
        error=str(exc),
        path=request.url.path,
        method=request.method
    )

    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal server error",
            **({"detail": str(exc)} if settings.ENVIRONMENT == "development" else {})
        }
    )


# Startup event
@app.on_event("startup")
async def startup_event():
    """Run on application startup."""
    logger.info(
        "Starting Togi Backend",
        environment=settings.ENVIRONMENT,
        port=settings.PORT
    )
    if not settings.extension_ids:
        logger.warning("EXTENSION_IDS is empty: Chrome extension sign-in is disabled")
    if not settings.feedback_team_user_ids:
        logger.warning("FEEDBACK_TEAM_USER_IDS is empty: the feedback dashboard is closed to everyone")

    # Initialize database tables (if needed)
    # Note: In production, use Alembic migrations instead
    if settings.ENVIRONMENT == "development":
        try:
            init_db()
            logger.info("Database initialized")
        except Exception as e:
            logger.warning("Database initialization skipped", error=str(e))


# Shutdown event
@app.on_event("shutdown")
async def shutdown_event():
    """Run on application shutdown."""
    logger.info("Shutting down Togi Backend")


# Mount Socket.IO
socket_app = socketio.ASGIApp(
    sio,
    app,
    socketio_path="socket.io"
)


# Print startup banner
if __name__ == "__main__":
    import uvicorn

    print("""
╔═══════════════════════════════════════╗
║   Togi Python Backend Started         ║
╚═══════════════════════════════════════╝

🚀 Server:     http://localhost:{PORT}
🏥 Health:     http://localhost:{PORT}/health
🔌 Socket.IO:  Connected
🗄️  Database:   Configured
📧 Redis:      Configured

Environment: {ENV}
    """.format(PORT=settings.PORT, ENV=settings.ENVIRONMENT))

    uvicorn.run(
        "app.main:socket_app",
        host="0.0.0.0",
        port=settings.PORT,
        reload=settings.ENVIRONMENT == "development",
        log_level="info"
    )
