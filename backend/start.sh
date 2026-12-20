#!/bin/bash

# Togi Python Backend Startup Script
# This script starts all required services for the Python backend

set -e

echo "╔═══════════════════════════════════════╗"
echo "║   Starting Togi Python Backend        ║"
echo "╚═══════════════════════════════════════╝"
echo ""

# Check if virtual environment exists
if [ ! -d ".venv" ]; then
    echo "❌ Virtual environment not found!"
    echo "Please run: python -m venv .venv"
    exit 1
fi

# Activate virtual environment
echo "🔧 Activating virtual environment..."
source .venv/bin/activate

# Check if .env exists
if [ ! -f ".env" ]; then
    echo "❌ .env file not found!"
    echo "Please copy .env.example to .env and configure it"
    exit 1
fi

# Check PostgreSQL
echo "🔍 Checking PostgreSQL connection..."
if ! python -c "from app.database import engine; engine.connect()" 2>/dev/null; then
    echo "❌ Cannot connect to PostgreSQL!"
    echo "Please check your DATABASE_URL in .env"
    exit 1
fi
echo "✅ PostgreSQL connected"

# Check Redis
echo "🔍 Checking Redis connection..."
if ! redis-cli ping > /dev/null 2>&1; then
    echo "❌ Redis is not running!"
    echo "Please start Redis: brew services start redis (macOS) or sudo systemctl start redis (Linux)"
    exit 1
fi
echo "✅ Redis connected"

# Run migrations
echo "🔄 Running database migrations..."
alembic upgrade head || {
    echo "⚠️  Migrations failed, initializing database directly..."
    python db_init.py
}

echo ""
echo "✅ All checks passed!"
echo ""
echo "Starting services..."
echo ""

# Check if tmux is available
if command -v tmux &> /dev/null; then
    echo "Using tmux for multiple services..."

    # Kill existing sessions
    tmux kill-session -t togi-backend 2>/dev/null || true
    tmux kill-session -t togi-celery 2>/dev/null || true

    # Start backend
    tmux new-session -d -s togi-backend "cd $(pwd) && source .venv/bin/activate && uvicorn app.main:socket_app --host 0.0.0.0 --port 3001 --reload"
    echo "✅ Backend started (tmux session: togi-backend)"

    # Start Celery worker + beat
    tmux new-session -d -s togi-celery "cd $(pwd) && source .venv/bin/activate && celery -A app.jobs.celery_app:celery_app worker -Q celery,scan --beat -l info"
    echo "✅ Celery worker + beat started (tmux session: togi-celery)"

    echo ""
    echo "╔═══════════════════════════════════════╗"
    echo "║   Togi Python Backend Running!        ║"
    echo "╚═══════════════════════════════════════╝"
    echo ""
    echo "🚀 Backend:    http://localhost:3001"
    echo "🏥 Health:     http://localhost:3001/health"
    echo "📚 API Docs:   http://localhost:3001/api/docs"
    echo ""
    echo "View logs:"
    echo "  Backend:  tmux attach -t togi-backend"
    echo "  Celery:   tmux attach -t togi-celery"
    echo ""
    echo "Stop services:"
    echo "  tmux kill-session -t togi-backend"
    echo "  tmux kill-session -t togi-celery"
    echo ""
else
    echo "⚠️  tmux not found. Please install tmux or run services manually:"
    echo ""
    echo "Terminal 1 - Backend:"
    echo "  uvicorn app.main:socket_app --host 0.0.0.0 --port 3001 --reload"
    echo ""
    echo "Terminal 2 - Celery:"
    echo "  celery -A app.jobs.celery_app:celery_app worker -Q celery,scan --beat -l info"
    echo ""
fi
