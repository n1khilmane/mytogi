#!/bin/sh
# Docker entrypoint script for TOGI Backend
# Runs database migrations before starting the application

set -e  # Exit on error

echo "========================================="
echo "TOGI Backend Starting..."
echo "========================================="
echo ""

# Wait for PostgreSQL to be ready
echo "Waiting for PostgreSQL..."
until nc -z ${DATABASE_URL#*@} 5432 2>/dev/null || \
      python -c "import psycopg2; psycopg2.connect('${DATABASE_URL}')" 2>/dev/null; do
  echo -n "."
  sleep 1
done
echo ""
echo "✓ PostgreSQL is ready"

# Wait for Redis to be ready
echo "Waiting for Redis..."
until nc -z ${REDIS_URL#*//} 6379 2>/dev/null || \
      python -c "import redis; r=redis.from_url('${REDIS_URL}'); r.ping()" 2>/dev/null; do
  echo -n "."
  sleep 1
done
echo ""
echo "✓ Redis is ready"

# Schema comes from Alembic ONLY (rollout 03). The old `python db_init.py`
# (create_all) step was removed — the migration chain now bootstraps an empty
# database end-to-end (000_baseline root). db_init.py remains as a manual
# fallback tool; never run it automatically.
# alembic/env.py uses MIGRATION_DATABASE_URL (schema-owner role, SEC-2) when it is set and falls
# back to DATABASE_URL. Service containers normally do NOT carry the owner URL: deploy.sh
# migrates first, so here alembic only reads alembic_version (SELECT works for the app role).
if [ -n "${MIGRATION_DATABASE_URL:-}" ]; then
  echo "Running database migrations (MIGRATION_DATABASE_URL)..."
else
  echo "Running database migrations (DATABASE_URL)..."
fi
alembic upgrade head

if [ $? -eq 0 ]; then
  echo "✓ Database migrations completed successfully"
else
  echo "✗ Database migration failed"
  exit 1
fi
echo ""

echo "========================================="
echo "Starting application..."
echo "========================================="
echo ""

# Execute the main command (passed as arguments to this script)
exec "$@"
