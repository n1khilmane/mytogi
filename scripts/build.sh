#!/bin/bash
# TOGI Production Build Script
# Builds Docker images for production deployment

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}TOGI Production Build Script (backend images)${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# Check prerequisites
echo -e "${YELLOW}Checking prerequisites...${NC}"

if ! command -v docker &> /dev/null; then
    echo -e "${RED}Error: Docker is not installed${NC}"
    exit 1
fi

if ! command -v docker compose &> /dev/null; then
    echo -e "${RED}Error: Docker Compose is not installed${NC}"
    exit 1
fi

echo -e "${GREEN}✓ Docker and Docker Compose are installed${NC}"
echo ""

# Check if .env.prod exists
if [ ! -f .env.prod ]; then
    echo -e "${YELLOW}Warning: .env.prod not found${NC}"
    echo "Creating from template..."
    cp .env.prod.example .env.prod
    echo -e "${RED}IMPORTANT: Edit .env.prod with your production values before deploying!${NC}"
    echo ""
fi

# Get git commit hash for versioning
if command -v git &> /dev/null && [ -d .git ]; then
    GIT_COMMIT=$(git rev-parse --short HEAD)
    echo -e "${GREEN}Building version: ${GIT_COMMIT}${NC}"
else
    GIT_COMMIT="latest"
    echo -e "${YELLOW}Git not found, using 'latest' tag${NC}"
fi
echo ""

# Frontend is NOT built here: .github/workflows/frontend-ci.yml builds dist/ and
# rsyncs it to /opt/togi/togi/dist on every push to dev (nginx bind-mounts it).

# Build backend images
echo -e "${YELLOW}Building backend images...${NC}"
docker compose -f docker-compose.prod.yml build \
    --build-arg BUILDKIT_INLINE_CACHE=1

if [ $? -eq 0 ]; then
    echo -e "${GREEN}✓ Backend images built successfully${NC}"
else
    echo -e "${RED}✗ Backend build failed${NC}"
    exit 1
fi
echo ""

# Tag images with commit hash
echo -e "${YELLOW}Tagging images with version ${GIT_COMMIT}...${NC}"
docker tag togi-backend:latest togi-backend:${GIT_COMMIT} 2>/dev/null || true
echo -e "${GREEN}✓ Images tagged${NC}"
echo ""

# Clean up dangling images
echo -e "${YELLOW}Cleaning up dangling images...${NC}"
docker image prune -f
echo -e "${GREEN}✓ Cleanup complete${NC}"
echo ""

# Show image sizes
echo -e "${YELLOW}Image sizes:${NC}"
docker images | grep togi | grep -E "(latest|${GIT_COMMIT})"
echo ""

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Build completed successfully!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${YELLOW}Next steps:${NC}"
echo "1. Review .env.prod configuration"
echo "2. Run ./scripts/deploy.sh to deploy"
echo ""
