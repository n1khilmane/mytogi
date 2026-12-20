"""
Health check endpoints for load balancer and monitoring.

Provides two endpoints:
1. /health - Basic health check for load balancer (fast, no dependencies)
2. /health/detailed - Detailed health check with dependency validation
"""

import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.ratelimit import limiter
from app.redis_client import get_redis

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/health", status_code=status.HTTP_200_OK)
@limiter.exempt
async def health_check() -> Dict[str, Any]:
    """
    Basic health check for load balancer.

    Returns HTTP 200 if the application is running.
    Does not check dependencies to ensure fast response.

    This endpoint is used by:
    - DigitalOcean App Platform health checks
    - Docker healthcheck in Dockerfile
    - GitHub Actions deployment verification
    """
    return {
        "status": "ok",
        "environment": settings.ENVIRONMENT,
        "service": "togi-backend",
        "version": "1.0.0"
    }


@router.get("/health/detailed", status_code=status.HTTP_200_OK)
@limiter.exempt
async def detailed_health_check(db: Session = Depends(get_db)) -> JSONResponse:
    """
    Detailed health check with dependency validation.

    Checks:
    - Database connectivity (PostgreSQL)
    - Redis connectivity (Celery broker)

    Returns:
    - HTTP 200 if all dependencies are healthy
    - HTTP 503 if any dependency is unhealthy

    This endpoint should be used for:
    - Manual debugging and troubleshooting
    - Monitoring dashboards
    - Pre-deployment validation

    DO NOT use this for load balancer health checks (too slow).
    """
    checks: Dict[str, bool] = {
        "database": False,
        "redis": False
    }

    errors: Dict[str, str] = {}

    # Check database connectivity
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = True
        logger.debug("Database health check passed")
    except Exception as e:
        error_msg = f"Database connection failed: {str(e)}"
        logger.error(error_msg)
        errors["database"] = error_msg

    # Check Redis connectivity
    try:
        get_redis().ping()
        checks["redis"] = True
        logger.debug("Redis health check passed")
    except Exception as e:
        error_msg = f"Redis connection failed: {str(e)}"
        logger.error(error_msg)
        errors["redis"] = error_msg

    # Determine overall health status
    all_healthy = all(checks.values())

    response_data = {
        "status": "healthy" if all_healthy else "degraded",
        "environment": settings.ENVIRONMENT,
        "service": "togi-backend",
        "version": "1.0.0",
        "checks": checks
    }

    # Include error details if any check failed
    if errors:
        response_data["errors"] = errors

    # Return 503 Service Unavailable if any dependency is down
    status_code = status.HTTP_200_OK if all_healthy else status.HTTP_503_SERVICE_UNAVAILABLE

    return JSONResponse(
        status_code=status_code,
        content=response_data
    )


@router.get("/health/ready", status_code=status.HTTP_200_OK)
@limiter.exempt
async def readiness_check(db: Session = Depends(get_db)) -> JSONResponse:
    """
    Kubernetes-style readiness probe.

    Checks if the service is ready to accept traffic.
    Similar to detailed health check but used specifically for
    container orchestration readiness probes.

    Returns:
    - HTTP 200 if ready to serve traffic
    - HTTP 503 if not ready
    """
    try:
        # Check database connection
        db.execute(text("SELECT 1"))

        # Check Redis connection
        get_redis().ping()

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "ready"}
        )
    except Exception as e:
        logger.error(f"Readiness check failed: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not ready",
                "error": str(e)
            }
        )


@router.get("/health/live", status_code=status.HTTP_200_OK)
@limiter.exempt
async def liveness_check() -> Dict[str, str]:
    """
    Kubernetes-style liveness probe.

    Checks if the application is alive (not deadlocked).
    Does not check dependencies - only verifies the process is running.

    Returns HTTP 200 if the process is alive.
    """
    return {"status": "alive"}
