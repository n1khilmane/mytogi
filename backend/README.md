# Togi Python Backend

FastAPI-based backend for Togi task management application, migrated from Node.js/Express.

## Architecture Overview

### Tech Stack

- **Web Framework**: FastAPI 0.104+
- **Database**: PostgreSQL 14+ with SQLAlchemy 2.0
- **Real-time**: python-socketio (ASGI)
- **Background Jobs**: Celery + Redis
- **Authentication**: JWT (python-jose)
- **AI**: Google Gemini Pro
- **APIs**: Gmail API, Google Calendar API

### Project Structure

```
backend_py/
├── app/
│   ├── __init__.py
│   ├── main.py                 # FastAPI application entry point
│   ├── config.py               # Settings and configuration
│   ├── database.py             # SQLAlchemy setup
│   ├── models.py               # Database models (9 models)
│   ├── schemas.py              # Pydantic request/response schemas
│   ├── auth.py                 # JWT authentication
│   ├── realtime.py             # Socket.IO configuration
│   ├── ratelimit.py            # Rate limiting setup
│   ├── utils.py                # Utility functions
│   ├── routes/                 # API endpoints
│   │   ├── auth.py             # Authentication routes
│   │   ├── tasks.py            # Task CRUD operations
│   │   ├── suggestions.py      # AI suggestions
│   │   ├── recaps.py           # Daily recaps
│   │   └── integrations.py     # Email/meeting scans
│   ├── services/               # Business logic
│   │   ├── ai/
│   │   │   └── gemini.py       # AI action item extraction
│   │   ├── gmail/
│   │   │   └── gmail.py        # Gmail integration
│   │   ├── meetings/
│   │   │   └── meetings.py     # Calendar integration
│   │   └── followups/
│   │       └── followups.py    # Follow-up checking
│   └── jobs/                   # Background tasks
│       ├── celery_app.py       # Celery configuration
│       └── tasks.py            # Celery tasks
├── alembic/                    # Database migrations
│   ├── versions/
│   ├── env.py
│   └── script.py.mako
├── requirements.txt            # Python dependencies
├── .env.example                # Environment template
├── alembic.ini                 # Alembic configuration
├── db_init.py                  # Database initialization
└── README.md                   # This file
```

## Database Schema

### Models (9 total)

1. **User** - User accounts with OAuth and HubSpot settings
2. **Task** - Tasks with subtasks, priorities, and deal context
3. **SubTask** - Task breakdowns
4. **AISuggestion** - AI-extracted action items
5. **DailyRecap** - Daily activity statistics
6. **DealContext** - HubSpot deal information
7. **ExecutionTelemetry** - User action tracking
8. **EmailProcessed** - Email processing log
9. **MeetingProcessed** - Meeting processing log

### Enums

- **Priority**: high, medium, low
- **TaskStatus**: not_categorized, needs_attention, pending, scheduled, completed
- **TaskSource**: email, meeting, manual
- **UserRole**: sdr, standard, sm

## API Endpoints

### Authentication (`/api/auth`)

- `POST /register` - Create new user
- `POST /login` - Login with email/password
- `GET /google` - Get Google OAuth URL
- `GET /google/callback` - Handle OAuth callback

### Tasks (`/api/tasks`)

- `GET /` - List all tasks
- `GET /{id}` - Get single task
- `POST /` - Create task
- `PATCH /{id}` - Update task
- `POST /{id}/complete` - Toggle completion
- `POST /reorder` - Reorder tasks
- `DELETE /{id}` - Delete task
- `POST /{id}/subtasks` - Create subtask
- `PATCH /subtasks/{id}` - Update subtask

### AI Suggestions (`/api/suggestions`)

- `GET /` - List active suggestions
- `POST /{id}/accept` - Accept and convert to task
- `POST /{id}/dismiss` - Dismiss suggestion
- `POST /reorder` - Reorder suggestions

### Daily Recaps (`/api/recaps`)

- `GET /daily?date=YYYY-MM-DD` - Get daily stats

### Integrations (`/api/integrations`)

- `POST /gmail/scan` - Trigger email scan
- `POST /meetings/scan` - Trigger meeting scan

## Socket.IO Events

### Emitted by Server

**Task Events:**
- `task:created` - New task created
- `task:updated` - Task modified
- `task:deleted` - Task removed
- `tasks:reordered` - Tasks reordered
- `task:escalated` - Task escalated (follow-up)

**Suggestion Events:**
- `suggestion:accepted` - Suggestion accepted
- `suggestion:dismissed` - Suggestion dismissed
- `suggestions:reordered` - Suggestions reordered

**Subtask Events:**
- `subtask:created` - New subtask
- `subtask:updated` - Subtask modified

**Integration Events:**
- `email:scanned` - Email scan completed
- `meeting:scanned` - Meeting scan completed
- `followups:checked` - Follow-ups checked

### Authentication

Socket.IO connections require JWT token in auth handshake:
```javascript
const socket = io('http://localhost:3001', {
  auth: { token: 'JWT_TOKEN_HERE' }
});
```

## Background Jobs (Celery)

### Periodic Tasks (Celery Beat)

1. **Email Scanning** - Every 5 minutes (configurable)
   - Scans Gmail for new emails
   - Extracts action items using Gemini AI
   - Creates AI suggestions

2. **Meeting Scanning** - Every 15 minutes (configurable)
   - Scans Google Calendar events
   - Extracts action items from descriptions
   - Creates AI suggestions

3. **Follow-up Checking** - Every 60 minutes (configurable)
   - Finds overdue tasks
   - Identifies stale high-value deals
   - Escalates to "needs_attention" status

### Manual Triggers

- Email scan can be triggered via `/api/integrations/gmail/scan`
- Meeting scan via `/api/integrations/meetings/scan`
- All background tasks run per-user

## AI Integration

### Gemini AI Features

1. **Email Action Item Extraction**
   - Analyzes email subject and body
   - Considers deal value, urgency, customer type
   - Suggests priority, status, due date
   - Generates context reasoning

2. **Meeting Action Item Extraction**
   - Analyzes meeting transcripts/descriptions
   - Identifies commitments and follow-ups
   - Suggests priority based on deal stage

3. **Context Reasoning**
   - Explains why a task has specific priority
   - References deal value, deadlines, activity

### Prompts

See `app/services/ai/gemini.py` for full prompt templates.

## Security Features

### Authentication
- JWT tokens with configurable expiration
- bcrypt password hashing (10 rounds)
- Google OAuth 2.0 with offline access

### Rate Limiting
- General API: 100 requests / 15 minutes
- Auth endpoints: 10 requests / 15 minutes
- Configurable via SlowAPI

### Security Headers
- Content Security Policy (CSP)
- X-Frame-Options: DENY
- X-Content-Type-Options: nosniff
- X-XSS-Protection

### CORS
- Configured for specific frontend origin
- Credentials support enabled
- Preflight caching

## Development

### Running Locally

```bash
# Install dependencies
pip install -r requirements.txt

# Set up environment
cp .env.example .env
# Edit .env with your credentials

# Run migrations
alembic upgrade head

# Start server
uvicorn app.main:socket_app --reload

# Start Celery worker (separate terminal)
celery -A app.jobs.celery_app:celery_app worker -Q celery,scan --beat -l info
```

### Testing API

Interactive API docs available at:
- Swagger UI: `http://localhost:3001/api/docs`
- ReDoc: `http://localhost:3001/api/redoc`

### Database Management

```bash
# Create migration
alembic revision --autogenerate -m "Description"

# Apply migration
alembic upgrade head

# Rollback migration
alembic downgrade -1

# Check current version
alembic current

# View migration history
alembic history
```

### Celery Management

```bash
# Check active tasks
celery -A app.jobs.celery_app:celery_app inspect active

# Check scheduled tasks
celery -A app.jobs.celery_app:celery_app inspect scheduled

# Check registered tasks
celery -A app.jobs.celery_app:celery_app inspect registered

# Purge all tasks
celery -A app.jobs.celery_app:celery_app purge
```

## Environment Variables

See `.env.example` for all configuration options.

Critical variables:
- `DATABASE_URL` - PostgreSQL connection string
- `REDIS_URL` - Redis connection for Celery
- `JWT_SECRET` - Secret for JWT signing
- `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` - OAuth credentials
- `GEMINI_API_KEY` - Google AI API key
- `FRONTEND_URL` - CORS origin

## Migration from Node.js

### API Compatibility

100% API-compatible with Node.js backend:
- Same endpoint paths and methods
- Same request/response formats
- Same JWT token format
- Same Socket.IO event names
- Same error response structure

### Differences

1. **ORM**: Prisma → SQLAlchemy
2. **Background Jobs**: BullMQ → Celery
3. **Server**: Express → FastAPI
4. **WebSockets**: Socket.IO (Node) → python-socketio

### Rollback Strategy

Keep Node.js backend at port 3002 for quick rollback:
```bash
# Node.js backend
cd backend
PORT=3002 npm start

# Frontend switch
VITE_API_URL=http://localhost:3002
```

## Performance

### Optimizations

- SQLAlchemy connection pooling (10-30 connections)
- Async Socket.IO for non-blocking real-time
- Celery worker prefetch optimization
- Database indexes on common queries
- Pydantic model validation caching

### Monitoring

- Structured logging (structlog)
- Request timing middleware
- Celery task monitoring
- Database query logging (dev mode)

## Troubleshooting

### Common Issues

1. **ModuleNotFoundError**
   - Ensure virtual environment is activated
   - Reinstall requirements: `pip install -r requirements.txt`

2. **Database connection failed**
   - Check PostgreSQL is running: `pg_isready`
   - Verify DATABASE_URL format

3. **Celery tasks not running**
   - Check Redis is running: `redis-cli ping`
   - Verify Celery worker is running
   - Check Celery Beat scheduler is running

4. **Socket.IO connection failed**
   - Verify backend is running on correct port
   - Check CORS configuration
   - Inspect browser console for errors

See `SETUP.md` in project root for detailed troubleshooting guide.

## Contributing

### Code Style

- Follow PEP 8 conventions
- Use type hints for all functions
- Document all public APIs with docstrings
- Keep functions focused and testable

### Testing

```bash
# Run tests (when implemented)
pytest

# Coverage report
pytest --cov=app

# Type checking
mypy app
```

## License

Proprietary - All rights reserved

## Support

For issues or questions:
1. Check logs in terminal
2. Review API docs: http://localhost:3001/api/docs
3. Check database: `psql $DATABASE_URL`
4. Monitor Celery: `celery -A app.jobs.celery_app:celery_app inspect active`
