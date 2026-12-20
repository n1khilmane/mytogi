# Multi-stage Dockerfile for TOGI Backend
# Supports 3 run modes: API server, Celery worker, Celery beat
# Production-optimized with security hardening

# Stage 1: Base image with Python dependencies
FROM python:3.11-slim as base

# Set environment variables
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install system dependencies
RUN apt-get update && apt-get install -y \
    postgresql-client \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN groupadd -r togi && useradd -r -g togi togi

# Set working directory
WORKDIR /app

# Stage 2: Dependencies installation
FROM base as dependencies

# Copy only requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Stage 3: Production image
FROM base as production

# Copy installed dependencies from previous stage
COPY --from=dependencies /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=dependencies /usr/local/bin /usr/local/bin

# Copy application code
COPY --chown=togi:togi . /app

# Copy entrypoint script (sh invocation avoids needing execute bit)
COPY --chown=togi:togi docker-entrypoint.sh /app/docker-entrypoint.sh

# Feedback ticket attachments (FEEDBACK_UPLOAD_DIR). Owned by togi so the named
# volume mounted here (docker-compose.prod.yml) starts out writable.
RUN mkdir -p /app/uploads/feedback && chown -R togi:togi /app/uploads

# Switch to non-root user
USER togi

# Expose port (configurable via environment)
EXPOSE 3001

# Health check for load balancer
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:${PORT:-3001}/health || exit 1

# Set entrypoint to run migrations before starting
ENTRYPOINT ["/bin/sh", "/app/docker-entrypoint.sh"]

# Default command (can be overridden for worker/beat)
CMD ["uvicorn", "app.main:socket_app", "--host", "0.0.0.0", "--port", "3001"]
