#!/bin/bash
# TOGI Production Deployment Script
# Deploys TOGI to production with zero-downtime rolling restart

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}TOGI Production Deployment Script${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# Check if .env.prod exists
if [ ! -f .env.prod ]; then
    echo -e "${RED}Error: .env.prod not found!${NC}"
    echo "Please create .env.prod from .env.prod.example"
    exit 1
fi

# Refuse to deploy with a group- or world-accessible secrets file (SEC-8).
# compose reads env_file in the CLI process (as the invoking user) and injects values as
# container env, so 600 does not affect containers. Run this script as root or as the file owner (togi).
ENV_MODE=$(stat -c '%a' .env.prod 2>/dev/null || stat -f '%Lp' .env.prod)
case "$ENV_MODE" in
    ?00|?0|0) ;;  # owner-only (e.g. 600, 400, 700)
    *)
        echo -e "${RED}Error: .env.prod mode is $ENV_MODE (group/world accessible)!${NC}"
        echo "Fix with: chmod 600 .env.prod"
        exit 1
        ;;
esac

# Verify critical environment variables
echo -e "${YELLOW}Verifying environment configuration...${NC}"
source .env.prod

if [ "$JWT_SECRET" = "GENERATE_SECURE_SECRET_HERE" ]; then
    echo -e "${RED}Error: JWT_SECRET not configured!${NC}"
    echo "Generate with: openssl rand -hex 32"
    exit 1
fi

if [ -z "$TOKEN_ENCRYPTION_KEY" ] || [ "$TOKEN_ENCRYPTION_KEY" = "GENERATE_FERNET_KEY_HERE" ]; then
    echo -e "${RED}Error: TOKEN_ENCRYPTION_KEY not configured!${NC}"
    echo "Generate with: python -c \"from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())\""
    exit 1
fi

if [ "$POSTGRES_PASSWORD" = "CHANGE_THIS_PASSWORD" ]; then
    echo -e "${RED}Error: POSTGRES_PASSWORD not configured!${NC}"
    exit 1
fi

# SEC-2: postgres/pg_hba.conf rejects the superuser over TCP. If the app still connects as
# `togi`, recreating the containers would be a full outage, so stop before touching anything.
DB_URL_USER=$(printf '%s' "${DATABASE_URL:-}" | sed -E 's#^[a-z0-9+]+://([^:@/]+).*#\1#')
if [ "$DB_URL_USER" = "${POSTGRES_USER:-togi}" ] && grep -qE '^host[[:space:]]+all[[:space:]]+togi[[:space:]].*reject' postgres/pg_hba.conf 2>/dev/null; then
    echo -e "${RED}Error: DATABASE_URL still connects as the superuser '${DB_URL_USER}', which postgres/pg_hba.conf rejects.${NC}"
    echo "Run scripts/db_roles.sh and point DATABASE_URL at togi_app first (SEC-2 runbook)."
    exit 1
fi

# Migrations run as the schema owner (SEC-2). The owner URL lives in .env.migrate (mode 600),
# deliberately NOT in .env.prod: every service loads .env.prod as env_file, and only the
# one-off migration container should ever hold DDL credentials. Unset = legacy behaviour.
MIGRATE_ENV_ARGS=()
if [ -f .env.migrate ]; then
    MIGRATE_MODE=$(stat -c '%a' .env.migrate 2>/dev/null || stat -f '%Lp' .env.migrate)
    case "$MIGRATE_MODE" in
        ?00|?0|0) ;;
        *)
            echo -e "${RED}Error: .env.migrate mode is $MIGRATE_MODE (group/world accessible)!${NC}"
            echo "Fix with: chmod 600 .env.migrate"
            exit 1
            ;;
    esac
    source .env.migrate
fi
if [ -n "${MIGRATION_DATABASE_URL:-}" ]; then
    # passed by name (value from our environment) so it never shows up in `ps`
    export MIGRATION_DATABASE_URL
    MIGRATE_ENV_ARGS=(-e MIGRATION_DATABASE_URL)
    echo -e "${GREEN}✓ Migrations will run as the schema owner (MIGRATION_DATABASE_URL)${NC}"
else
    echo -e "${YELLOW}Warning: MIGRATION_DATABASE_URL not set; migrating with DATABASE_URL (pre-SEC-2 behaviour)${NC}"
fi

echo -e "${GREEN}✓ Environment configuration verified${NC}"
echo ""

# Run database migrations
echo -e "${YELLOW}Running database migrations...${NC}"
docker compose -f docker-compose.prod.yml run --rm "${MIGRATE_ENV_ARGS[@]}" api alembic upgrade head

if [ $? -eq 0 ]; then
    echo -e "${GREEN}✓ Database migrations completed${NC}"
else
    echo -e "${RED}✗ Database migration failed${NC}"
    exit 1
fi
echo ""

# Check if services are already running
if docker compose -f docker-compose.prod.yml ps | grep -q "Up"; then
    echo -e "${YELLOW}Performing rolling restart of existing services...${NC}"

    # Restart services with graceful shutdown
    docker compose -f docker-compose.prod.yml up -d --remove-orphans --force-recreate

else
    echo -e "${YELLOW}Starting services for the first time...${NC}"
    docker compose -f docker-compose.prod.yml up -d
fi
echo ""

# Wait for services to be healthy
echo -e "${YELLOW}Waiting for services to be healthy...${NC}"
MAX_WAIT=60
WAITED=0

while [ $WAITED -lt $MAX_WAIT ]; do
    HEALTH=$(docker compose -f docker-compose.prod.yml ps --format json | jq -r '.[].Health' 2>/dev/null || echo "starting")

    if echo "$HEALTH" | grep -q "healthy"; then
        echo -e "${GREEN}✓ Services are healthy${NC}"
        break
    fi

    echo -n "."
    sleep 2
    WAITED=$((WAITED + 2))
done
echo ""

if [ $WAITED -ge $MAX_WAIT ]; then
    echo -e "${YELLOW}Warning: Health check timeout. Checking service status...${NC}"
fi

# Verify all containers are running
echo -e "${YELLOW}Checking container status...${NC}"
docker compose -f docker-compose.prod.yml ps
echo ""

# Test health endpoint
echo -e "${YELLOW}Testing health endpoint...${NC}"
sleep 5  # Give services a moment to fully start

if docker compose -f docker-compose.prod.yml exec -T api curl -f http://localhost:3001/health &>/dev/null; then
    echo -e "${GREEN}✓ Health endpoint responding${NC}"
else
    echo -e "${RED}✗ Health endpoint not responding${NC}"
    echo "Showing API logs:"
    docker compose -f docker-compose.prod.yml logs --tail=20 api
    exit 1
fi
echo ""

# Encrypt any plaintext credentials. Runs only now, with the new code live: old code must
# never see ciphertext (it would refresh with it and wipe the user's Google connection).
# Failure aborts the deploy (non-zero exit); the script is idempotent, so fix and re-run.
# Rollback to a pre-encryption build: run
#   docker compose -f docker-compose.prod.yml exec -T api python scripts/encrypt_credentials.py --decrypt
# BEFORE deploying the old image (old code cannot read ciphertext).
echo -e "${YELLOW}Encrypting stored credentials...${NC}"
if docker compose -f docker-compose.prod.yml exec -T api python scripts/encrypt_credentials.py; then
    echo -e "${GREEN}✓ Credentials encrypted${NC}"
else
    echo -e "${RED}✗ Some credentials could not be encrypted (see output above)${NC}"
    echo "Deploy FAILED. Fix the cause (usually TOKEN_ENCRYPTION_KEY) and re-run; the script is idempotent."
    exit 1
fi

# Guard: no plaintext and no undecryptable rows may remain (e.g. an old key dropped mid-rotation).
echo -e "${YELLOW}Checking stored credentials...${NC}"
if docker compose -f docker-compose.prod.yml exec -T api python scripts/encrypt_credentials.py --check; then
    echo -e "${GREEN}✓ All stored credentials encrypted and decryptable${NC}"
else
    echo -e "${RED}✗ Credential check failed: plaintext or undecryptable rows remain (counts above)${NC}"
    echo "If keys were rotated, restore the old key to TOKEN_ENCRYPTION_KEY (comma-separated, new key first)."
    exit 1
fi
echo ""

# Test API endpoint through nginx (if nginx is running)
if docker compose -f docker-compose.prod.yml ps nginx | grep -q "Up"; then
    echo -e "${YELLOW}Testing nginx proxy...${NC}"
    if docker compose -f docker-compose.prod.yml exec -T nginx wget -q -O- http://localhost/health &>/dev/null; then
        echo -e "${GREEN}✓ Nginx proxy working${NC}"
    else
        echo -e "${YELLOW}Warning: Nginx proxy not responding (may need SSL configuration)${NC}"
    fi
    echo ""
fi

# Clean up old containers and images
echo -e "${YELLOW}Cleaning up old containers and images...${NC}"
docker system prune -f --volumes=false
echo -e "${GREEN}✓ Cleanup complete${NC}"
echo ""

# Show service status
echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}Deployment Summary${NC}"
echo -e "${BLUE}========================================${NC}"
docker compose -f docker-compose.prod.yml ps
echo ""

# Show resource usage
echo -e "${BLUE}Resource Usage:${NC}"
docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}" $(docker compose -f docker-compose.prod.yml ps -q)
echo ""

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Deployment completed successfully!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${YELLOW}Next steps:${NC}"
echo "1. Check logs: ./scripts/logs.sh -f"
echo "2. Test the application in your browser"
echo "3. Monitor resource usage: docker stats"
echo ""
