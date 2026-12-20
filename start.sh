#!/bin/bash

# Togi MVP - Quick Start Script
# This script automates the local setup process

set -e  # Exit on error

echo "╔══════════════════════════════════════════╗"
echo "║   Togi MVP - Local Setup Script         ║"
echo "╚══════════════════════════════════════════╝"
echo ""

# Check Docker
echo "🔍 Checking prerequisites..."
if ! command -v docker &> /dev/null; then
    echo "❌ Docker is not installed. Please install Docker first."
    exit 1
fi
echo "✅ Docker found"

# Check Node
if ! command -v node &> /dev/null; then
    echo "❌ Node.js is not installed. Please install Node.js first."
    exit 1
fi
echo "✅ Node.js found ($(node --version))"

echo ""
echo "📦 Starting Docker containers..."

# Start PostgreSQL
if docker ps -a | grep -q togi-postgres; then
    echo "  PostgreSQL container exists, starting..."
    docker start togi-postgres
else
    echo "  Creating PostgreSQL container..."
    docker run -d \
      --name togi-postgres \
      -e POSTGRES_PASSWORD=postgres \
      -e POSTGRES_DB=togi \
      -p 5432:5432 \
      postgres:14
fi

# Start Redis
if docker ps -a | grep -q togi-redis; then
    echo "  Redis container exists, starting..."
    docker start togi-redis
else
    echo "  Creating Redis container..."
    docker run -d \
      --name togi-redis \
      -p 6379:6379 \
      redis:7
fi

# Wait for services to be ready
echo ""
echo "⏳ Waiting for services to be ready..."
sleep 5

echo ""
echo "🔧 Setting up backend..."

# Check if .env exists
if [ ! -f "backend/.env" ]; then
    echo "  Creating backend/.env from template..."
    cp backend/.env.example backend/.env
    echo ""
    echo "⚠️  IMPORTANT: You need to configure backend/.env with:"
    echo "   - GOOGLE_CLIENT_ID"
    echo "   - GOOGLE_CLIENT_SECRET"
    echo "   - GEMINI_API_KEY"
    echo ""
    echo "   See TESTING_GUIDE.md for instructions on getting these keys."
    echo ""
    read -p "Press Enter once you've configured backend/.env..."
else
    echo "  ✅ backend/.env already exists"
fi

# Install backend dependencies
echo "  Installing backend dependencies..."
cd backend
npm install --silent

# Generate Prisma client and push schema
echo "  Setting up database..."
npx prisma generate
npx prisma db push --skip-generate

cd ..

# Setup frontend
echo ""
echo "🔧 Setting up frontend..."

if [ ! -f ".env" ]; then
    echo "  Creating .env from template..."
    cp .env.example .env
else
    echo "  ✅ .env already exists"
fi

echo "  Installing frontend dependencies (this may take a minute)..."
npm install --silent

echo ""
echo "╔══════════════════════════════════════════╗"
echo "║   Setup Complete! 🎉                     ║"
echo "╚══════════════════════════════════════════╝"
echo ""
echo "To start the application:"
echo ""
echo "  Terminal 1 (Backend):"
echo "  $ cd backend && npm run dev"
echo ""
echo "  Terminal 2 (Frontend):"
echo "  $ npm run dev"
echo ""
echo "Then open: http://localhost:8080"
echo ""
echo "📚 See TESTING_GUIDE.md for detailed testing instructions"
echo ""
