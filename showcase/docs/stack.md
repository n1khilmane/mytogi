# Stack and infrastructure

The whole of Togi ran on one small DigitalOcean droplet: 1 vCPU, about 2 GB of RAM and 2 GB of swap. That was a deliberate choice. Two engineers with two pilot users don't need Kubernetes. They need one box they understand completely, with a restore path that takes minutes.

## As-built deployment

```mermaid
flowchart LR
  subgraph Clients
    EXT["Chrome extension<br/>(MV3, Gmail sidebar)"]
    WEB["React dashboard"]
  end
  subgraph Google
    GMAIL["Gmail API"]
    CAL["Calendar API"]
    GEM["Gemini 2.5 Flash"]
  end
  subgraph DO["DigitalOcean droplet, Docker Compose"]
    NGX["nginx<br/>TLS, rate limits,<br/>static SPA"]
    API["api<br/>FastAPI + Socket.IO"]
    AGENT["agent<br/>FastAPI + LangGraph<br/>(later disabled)"]
    W["celery-worker"]
    SW["celery-scan-worker<br/>(per-user fan-out)"]
    AW["celery-architecture-worker<br/>(solo pool, 256 MB)"]
    BEAT["celery-beat"]
    PG[("PostgreSQL 14")]
    RD[("Redis 7<br/>broker, cache,<br/>rate limits, pub/sub")]
  end
  EXT -- "/api, /socket.io" --> NGX
  WEB --> NGX
  NGX --> API
  NGX --> AGENT
  API --> PG
  API --> RD
  BEAT --> RD
  RD --> W & SW & AW
  SW --> GMAIL & CAL
  W & SW & AW --> GEM
  W & SW & AW --> PG
  AGENT --> PG
  AGENT --> GEM
```

One origin served everything: nginx delivered the built React app, `/api` and `/socket.io` from a single host. That avoided CORS, and it meant the Chrome extension could pin one host permission before it was published. See [decisions](decisions.md#single-origin-on-the-droplet-not-vercel).

## Components

| Layer | Tech | Notes |
|---|---|---|
| **Backend API** | Python 3.11, FastAPI, SQLAlchemy 2, Pydantic 2, python-socketio | Real-time card updates over Socket.IO, with `AsyncRedisManager` fanning out across workers |
| **Background jobs** | Celery 5.5 + beat, Redis broker | Scheduled inbox and sent-mail scans, fanned out to one task per user on a dedicated `scan` queue; a separate solo-pool worker for the classifier |
| **Database** | PostgreSQL 14, Alembic | Alembic is the only schema authority; migrations auto-run on container start |
| **Cache and limits** | Redis 7 (100 MB cap) | Broker, per-user API rate limiter and Socket.IO pub/sub on one instance |
| **AI** | Gemini 2.5 Flash through `google-genai`, thinking budget 0, temperature 0 | 8 LLM call sites, every call logged to `model_invocations` with prompt version, tokens and latency |
| **Agent** | Separate FastAPI service, LangGraph, Gemini | Chat agent with 8 tools; actions that send anything (email drafts) need explicit user approval. Later switched off in production: the chat UI was disabled and the container was removed from the prod compose file |
| **Chrome extension** | React 18, TypeScript, Vite, Manifest V3, InboxSDK, Shadow DOM | The main product surface; the service worker handles API calls, caching and retries |
| **Dashboard** | React 18, TypeScript, Vite, TanStack Query 5, Tailwind, shadcn/ui | 11 lazy-loaded routes; entry bundle cut from 1.9 MB to about 415 KB |
| **Integrations** | Gmail API, Google Calendar API, Google OAuth 2.0, HubSpot (optional) | OAuth tokens encrypted at rest (Fernet), revocable sessions |

## Delivery

| What | How |
|---|---|
| Backend CI/CD | GitHub Actions running ruff (blocking), vulture (dead code), deptry (dependency hygiene) and pytest against a real Postgres |
| Frontend | GitHub Actions builds `dist/` on push to `dev` and rsyncs it to the droplet; nginx serves it |
| Extension | Push a tag `ext-v<version>` → CI asserts the tag matches the manifest version → builds → uploads a draft to the Chrome Web Store |
| Agent | A separate CI workflow, including a two-user tenant-isolation test |
| Deploy | `build.sh` then `deploy.sh` on the droplet: `alembic upgrade head`, then force-recreate the containers |
| TLS | certbot with a webroot challenge and an nginx reload hook, renewed by a systemd timer |
| Disaster recovery | A frozen "golden" DigitalOcean snapshot plus a git tag; restoring a droplet from it takes about 3 minutes |
| Load testing | Locust in an isolated compose project with Gemini mocked out (see [engineering](engineering.md#load-test)) |

## Branching

`main` was frozen at the golden snapshot. All work went to `dev` through PRs; the droplet ran `dev`. Large features shipped as **stacked PR series**, for example the 7-PR architecture-classifier stack from `arch-1-schema` to `arch-7-read-api`, merged in order and kept dark behind feature flags until their evals passed.
