# TOGI - Sales Deal Intelligence & Task Automation

AI-powered sales assistant that understands deal context over time and ensures important deals never slip through the cracks. Built for salespeople managing multiple parallel deals with email conversations, meetings, and follow-ups.

[![Backend CI/CD](https://github.com/your-username/togi/actions/workflows/backend-ci-cd.yml/badge.svg)](https://github.com/your-username/togi/actions/workflows/backend-ci-cd.yml)
[![Frontend CI](https://github.com/your-username/togi/actions/workflows/frontend-ci.yml/badge.svg)](https://github.com/your-username/togi/actions/workflows/frontend-ci.yml)

## 🚀 Features

- **Deal Intelligence**: AI-powered deal context tracking with rolling snapshots
- **Smart Prioritization**: P0-P4 priority system based on urgency and importance
- **Gmail Integration**: Automatic email scanning and task extraction
- **Meeting Tracking**: Google Calendar integration for meeting follow-ups
- **Real-time Updates**: Socket.IO for live task updates
- **Background Processing**: Celery-based job scheduling for email/meeting scans
- **Gmail Add-on**: In-Gmail task management and suggestions

## 🛠️ Tech Stack

### Frontend
- **React 18** + **TypeScript** + **Vite**
- **shadcn-ui** components + **Tailwind CSS**
- **TanStack Query** for data fetching
- **Socket.IO Client** for real-time updates

### Backend
- **Python 3.11+** + **FastAPI**
- **PostgreSQL** (SQLAlchemy 2.0)
- **Redis** (Celery broker + cache)
- **Celery** + **Celery Beat** (background jobs)
- **Socket.IO** (python-socketio)
- **Google Gemini AI** for signal extraction

### External Integrations
- Gmail API
- Google Calendar API
- Google OAuth 2.0
- HubSpot (optional)

## 📋 Prerequisites

### For Local Development (Docker - Recommended)
- [Docker](https://www.docker.com/get-started) and Docker Compose
- [Node.js 18+](https://nodejs.org/) (for frontend)
- Git

### For Local Development (Without Docker)
- Python 3.11+
- PostgreSQL 14+
- Redis 7+
- Node.js 18+
- Git

## 🏃 Quick Start with Docker

**Recommended for new developers - sets up entire backend stack in minutes.**

### 1. Clone the repository

```bash
git clone https://github.com/your-username/togi.git
cd togi
```

### 2. Configure environment variables

```bash
# Frontend environment
cp .env.example .env
# Edit .env with your API URLs (defaults work for Docker)

# Backend environment
cp backend/.env.example backend/.env
# Edit backend/.env with your Google OAuth credentials and Gemini API key
```

**Required credentials:**
- Google OAuth Client ID and Secret: [Get from Google Cloud Console](https://console.cloud.google.com/apis/credentials)
- Gemini API Key: [Get from Google AI Studio](https://aistudio.google.com/app/apikey)

### 3. Start all services with Docker Compose

```bash
docker-compose up -d
```

This starts:
- PostgreSQL database (port 5432)
- Redis (port 6379)
- FastAPI backend (port 3001)
- Celery worker (background jobs)
- Celery beat (scheduler)

### 4. Run database migrations

```bash
docker-compose exec api alembic upgrade head
```

### 5. Start the frontend

```bash
npm install
npm run dev
```

Frontend available at: http://localhost:5173

### 6. View logs

```bash
# All services
docker-compose logs -f

# Specific service
docker-compose logs -f api
docker-compose logs -f celery-worker
docker-compose logs -f celery-beat
```

### 7. Stop services

```bash
docker-compose down

# Stop and remove volumes (⚠️ deletes all data)
docker-compose down -v
```

## 🔧 Local Development (Without Docker)

### Backend Setup

1. **Install Python dependencies**

```bash
cd backend
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

2. **Set up PostgreSQL database**

```bash
# Create database
createdb togi

# Or using psql
psql -U postgres
CREATE DATABASE togi;
\q
```

3. **Set up Redis**

```bash
# Install Redis (macOS)
brew install redis
brew services start redis

# Install Redis (Ubuntu)
sudo apt-get install redis-server
sudo systemctl start redis
```

4. **Configure environment**

```bash
cp .env.example .env
# Edit .env with your database URL, Redis URL, and API keys
```

5. **Run database migrations**

```bash
alembic upgrade head
```

6. **Start the backend server**

```bash
# Terminal 1: FastAPI server
uvicorn app.main:socket_app --host 0.0.0.0 --port 3001 --reload

# Terminal 2: Celery worker
celery -A app.jobs.celery_app worker -Q celery,scan --loglevel=info

# Terminal 3: Celery beat (scheduler)
celery -A app.jobs.celery_app beat --loglevel=info
```

### Frontend Setup

1. **Install dependencies**

```bash
npm install
```

2. **Configure environment**

```bash
cp .env.example .env
# Defaults should work for local development
```

3. **Start development server**

```bash
npm run dev
```

Frontend available at: http://localhost:5173

## 🧪 Running Tests

### Backend Tests

```bash
cd backend

# Run all tests
pytest

# Run with coverage
pytest --cov=app --cov-report=html

# Run specific test file
pytest tests/test_priority_engine.py -v
```

### Frontend Tests

```bash
# Linting
npm run lint

# Type checking
npx tsc --noEmit

# Build verification
npm run build
```

## 📦 Production Deployment

TOGI uses a hybrid deployment architecture:
- **Backend**: DigitalOcean App Platform (API + Workers + Databases)
- **Frontend**: Vercel (Global CDN)
- **CI/CD**: GitHub Actions

### Deployment Architecture

```
┌─────────────┐
│ Vercel CDN  │ → React SPA
└──────┬──────┘
       │
       v
┌──────────────────────────────────┐
│ DigitalOcean App Platform        │
│  - FastAPI + Socket.IO           │
│  - Celery Worker                 │
│  - Celery Beat                   │
│  - PostgreSQL (Managed)          │
│  - Redis (Managed)               │
└──────────────────────────────────┘
```

### One-Time Setup

See **[DEPLOYMENT.md](./DEPLOYMENT.md)** for complete deployment guide.

**Quick summary:**

1. **Create DigitalOcean infrastructure**

```bash
# Install doctl CLI
# https://docs.digitalocean.com/reference/doctl/how-to/install/

# Create databases
doctl databases create togi-postgres --engine pg --size db-s-1vcpu-1gb
doctl databases create togi-redis --engine redis --size db-s-1vcpu-1gb

# Create app
doctl apps create --spec .do/app.yaml
```

2. **Configure GitHub Secrets**

In repository → Settings → Secrets and variables → Actions:

- `DIGITALOCEAN_ACCESS_TOKEN`
- `DO_APP_ID_PRODUCTION`
- `DATABASE_URL_PRODUCTION`
- `JWT_SECRET`
- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GEMINI_API_KEY`
- `SLACK_WEBHOOK` (optional)

3. **Frontend deploy**

- `Frontend CI` builds `dist/` and rsyncs it to the droplet on every push to `dev`
- Repo secrets: `DROPLET_HOST`, `DROPLET_SSH_KEY`; see `docs/DEPLOYMENT.md`
- Served by the droplet nginx at `https://app.togi.example` (single origin with `/api`)

### Regular Deployments

```bash
# Make changes
git add .
git commit -m "feat: New feature"
git push origin main

# GitHub Actions automatically:
# ✓ Runs tests
# ✓ Builds Docker image
# ✓ Runs migrations
# ✓ Deploys to DigitalOcean
# ✓ Verifies health checks
# ✓ Deploys frontend to the droplet (push to dev)
```

**Total pipeline time:** ~10-15 minutes

### Rollback

```bash
# Option 1: Git revert
git revert <commit-hash>
git push origin main

# Option 2: DigitalOcean console
# App Platform → Deployments → Select previous → Rollback

# Option 3: doctl CLI
doctl apps create-deployment <app-id> --deployment-id <previous-deployment-id>
```

## 🗂️ Project Structure

```
togi/
├── src/                          # React Frontend
│   ├── pages/                    # Page components
│   ├── components/               # Reusable components
│   │   ├── tasks/                # Task management
│   │   ├── suggestions/          # AI suggestions
│   │   ├── mockups/              # Recap dashboard
│   │   └── ui/                   # shadcn-ui components
│   ├── hooks/                    # Custom React hooks
│   ├── lib/                      # API client, Socket.IO
│   └── contexts/                 # React contexts (Auth)
│
├── backend/                      # Python Backend
│   ├── app/
│   │   ├── main.py              # FastAPI entry point
│   │   ├── config.py            # Settings
│   │   ├── models.py            # SQLAlchemy models
│   │   ├── schemas.py           # Pydantic schemas
│   │   ├── routes/              # API endpoints
│   │   │   ├── auth.py
│   │   │   ├── tasks.py
│   │   │   ├── suggestions.py
│   │   │   ├── gmail.py
│   │   │   └── health.py        # Health checks
│   │   ├── services/            # Business logic
│   │   │   ├── ai/              # Gemini AI
│   │   │   ├── gmail/           # Gmail API
│   │   │   ├── meetings/        # Calendar API
│   │   │   ├── deals/           # Deal intelligence
│   │   │   │   ├── snapshot_manager.py
│   │   │   │   └── priority_engine.py
│   │   │   └── followups/
│   │   └── jobs/                # Celery tasks
│   │       ├── celery_app.py
│   │       └── tasks.py
│   ├── alembic/                 # Database migrations
│   └── tests/                   # Unit tests
│
├── .github/workflows/           # CI/CD pipelines
│   ├── backend-ci-cd.yml        # Backend pipeline
│   └── frontend-ci.yml          # Frontend pipeline
│
├── .do/                         # DigitalOcean config
│   └── app.yaml                 # App Platform spec
│
├── docker-compose.yml           # Local development
├── backend/Dockerfile           # Backend container
└── CLAUDE.md                    # Codebase instructions
```

## 📊 Database Models

### Core Models

- **User**: OAuth tokens, HubSpot integration
- **Task**: Tasks with deal context and P0-P4 priority
- **AISuggestion**: AI-extracted action items with signals
- **DealContext**: Rolling deal snapshot (~2000 tokens)
- **Contact**: Stakeholder tracking with power levels
- **ThreadSummary**: Email thread memory
- **SignalLog**: Audit trail for priority decisions

### Migrations

```bash
# Create new migration
cd backend
alembic revision --autogenerate -m "Description"

# Apply migrations
alembic upgrade head

# Rollback migration
alembic downgrade -1

# View current version
alembic current

# View migration history
alembic history
```

## 🔄 Background Jobs

Celery Beat schedules these recurring jobs:

| Job | Frequency | Description |
|-----|-----------|-------------|
| `scan-emails-all-users` | Every 5 minutes | Scan Gmail for new emails |
| `scan-meetings-all-users` | Every 15 minutes | Scan Google Calendar for meetings |
| `check-followups-all-users` | Every 60 minutes | Check for overdue follow-ups |

## 🔌 Socket.IO Events

### Server → Client

- `EMAIL_SCANNED`: Email scan completed
- `MEETING_SCANNED`: Meeting scan completed
- `FOLLOWUPS_CHECKED`: Follow-up check completed
- `TASK_ESCALATED`: Task priority escalated
- `SUGGESTION_ACCEPTED`: Suggestion accepted by user
- `SUGGESTION_DISMISSED`: Suggestion dismissed

### Client → Server

- `connect`: Authenticate with JWT
- `disconnect`: Clean up session

## 🔐 Environment Variables

### Backend (`.env`)

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | ✅ | PostgreSQL connection string |
| `REDIS_URL` | ✅ | Redis connection string |
| `JWT_SECRET` | ✅ | Secret for JWT tokens (32+ chars) |
| `GOOGLE_CLIENT_ID` | ✅ | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | ✅ | Google OAuth client secret |
| `GEMINI_API_KEY` | ✅ | Google Gemini API key |
| `FRONTEND_URL` | ✅ | Frontend URL for CORS |
| `ENVIRONMENT` | ✅ | `development` or `production` |
| `PORT` | ✅ | Server port (default: 3001) |
| `HUBSPOT_API_KEY` | ❌ | HubSpot API key (optional) |
| `SENTRY_DSN` | ❌ | Sentry error tracking (optional) |

### Frontend (`.env`)

| Variable | Required | Description |
|----------|----------|-------------|
| `VITE_API_URL` | ✅ | Backend API URL |
| `VITE_SOCKET_URL` | ✅ | Socket.IO server URL |

## 📝 API Documentation

When running in development mode:
- Swagger UI: http://localhost:3001/api/docs
- ReDoc: http://localhost:3001/api/redoc

Production mode disables docs for security.

## 🔍 Monitoring & Health Checks

### Health Endpoints

- `GET /health` - Basic health check (load balancer)
- `GET /health/detailed` - Detailed health with dependencies
- `GET /health/ready` - Readiness probe (Kubernetes-style)
- `GET /health/live` - Liveness probe

### Monitoring Tools

- **DigitalOcean**: Built-in metrics (CPU, memory, requests)
- **GitHub Actions**: Build/deploy status
- **Sentry**: Error tracking (optional)

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'feat: Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

### Commit Message Convention

Follow [Conventional Commits](https://www.conventionalcommits.org/):

- `feat:` New feature
- `fix:` Bug fix
- `docs:` Documentation changes
- `refactor:` Code refactoring
- `test:` Test changes
- `chore:` Build/tooling changes

## 📄 License

This project is proprietary and confidential.

## 🆘 Support

- **Issues**: [GitHub Issues](https://github.com/your-username/togi/issues)
- **Discussions**: [GitHub Discussions](https://github.com/your-username/togi/discussions)
- **Email**: support@yourdomain.com

## 🙏 Acknowledgments

- [shadcn-ui](https://ui.shadcn.com/) for beautiful components
- [FastAPI](https://fastapi.tiangolo.com/) for the amazing web framework
- [Google Gemini](https://ai.google.dev/) for AI capabilities

---

**Built with ❤️ for sales teams who need to stay on top of their deals.**
