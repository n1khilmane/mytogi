#!/bin/bash
# TOGI Log Viewing Script
# View logs from Docker containers

# Colors for output
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Default options
FOLLOW=""
SERVICE=""
TAIL="50"

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -f|--follow)
            FOLLOW="-f"
            shift
            ;;
        -n|--tail)
            TAIL="$2"
            shift 2
            ;;
        -h|--help)
            echo "TOGI Log Viewing Script"
            echo ""
            echo "Usage: ./scripts/logs.sh [OPTIONS] [SERVICE]"
            echo ""
            echo "Options:"
            echo "  -f, --follow         Follow log output"
            echo "  -n, --tail NUMBER    Number of lines to show (default: 50)"
            echo "  -h, --help           Show this help message"
            echo ""
            echo "Services:"
            echo "  nginx                Nginx reverse proxy logs"
            echo "  api                  FastAPI backend logs"
            echo "  celery-worker        Celery worker logs"
            echo "  celery-beat          Celery beat scheduler logs"
            echo "  postgres             PostgreSQL database logs"
            echo "  redis                Redis cache logs"
            echo "  (no service)         All services"
            echo ""
            echo "Examples:"
            echo "  ./scripts/logs.sh                    # Show last 50 lines from all services"
            echo "  ./scripts/logs.sh -f                 # Follow all logs"
            echo "  ./scripts/logs.sh api                # Show API logs"
            echo "  ./scripts/logs.sh -f api             # Follow API logs"
            echo "  ./scripts/logs.sh -n 100 api         # Show last 100 lines of API logs"
            exit 0
            ;;
        *)
            SERVICE="$1"
            shift
            ;;
    esac
done

# Check if docker-compose.prod.yml exists
if [ ! -f docker-compose.prod.yml ]; then
    echo -e "${RED}Error: docker-compose.prod.yml not found${NC}"
    exit 1
fi

# Build command
CMD="docker compose -f docker-compose.prod.yml logs --tail=$TAIL $FOLLOW"

if [ -n "$SERVICE" ]; then
    CMD="$CMD $SERVICE"
    echo -e "${BLUE}Showing logs for service: $SERVICE${NC}"
else
    echo -e "${BLUE}Showing logs for all services${NC}"
fi

if [ -n "$FOLLOW" ]; then
    echo -e "${BLUE}Press Ctrl+C to stop following${NC}"
fi

echo ""

# Execute command
$CMD
