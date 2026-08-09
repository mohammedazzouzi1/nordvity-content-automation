# Nordvity Content Automation

## Purpose

Nordvity Content Automation is a platform for automating social media content
workflows — from sourcing and processing content to publishing across
platforms, with AI assistance along the way.

## Current Status

**MVP under active development.** This repository currently contains only the
project bootstrap (Milestone 1): a monorepo skeleton, a minimal FastAPI
backend with a health check, a minimal Next.js frontend, and local Docker
infrastructure. No business features (social integrations, scraping,
downloading, video processing, publishing, authentication, AI, or analytics)
have been implemented yet.

## Architecture Overview

A decoupled backend/frontend monorepo:

- **backend** — FastAPI REST API, backed by PostgreSQL and Redis, with a
  worker process for background jobs.
- **frontend** — Next.js dashboard that consumes the backend API.
- **infrastructure** — deployment and infrastructure-as-code assets
  (placeholder for now).

Local development is orchestrated with Docker Compose.

## Tech Stack

| Layer      | Technology                          |
|------------|--------------------------------------|
| Backend    | Python 3.12+, FastAPI, Pydantic, Uvicorn |
| Frontend   | Next.js, TypeScript, Tailwind CSS    |
| Database   | PostgreSQL                           |
| Cache/Queue| Redis                                |
| Testing    | pytest (backend)                     |
| Infra      | Docker, Docker Compose               |

## Repository Structure

```
/
├── backend/            # FastAPI application
│   ├── app/
│   │   ├── api/         # route definitions
│   │   ├── core/         # config, settings
│   │   ├── models/        # DB models (future)
│   │   ├── schemas/       # Pydantic schemas
│   │   ├── services/      # business logic
│   │   ├── providers/     # external integrations
│   │   ├── workers/       # background jobs
│   │   ├── storage/        # storage access layer
│   │   └── main.py        # app entry point
│   ├── tests/
│   └── requirements.txt
├── frontend/            # Next.js + TypeScript + Tailwind app
├── infrastructure/       # deployment / IaC (placeholder)
├── docs/                 # documentation
├── scripts/               # dev/ops scripts
├── storage/                # local media storage (gitignored contents)
├── .env.example
├── docker-compose.yml
└── CLAUDE.md
```

## Local Development Prerequisites

- Python 3.12+
- Node.js 20+ and npm
- Docker + Docker Compose (for full-stack local runs)

## How to Start the Project

### Option A — Docker Compose (full stack)

The full stack — PostgreSQL, Redis, the FastAPI backend, a Celery worker, and
the Next.js frontend — runs entirely in Docker. You do not need PostgreSQL or
Redis installed on the host.

**1. Prerequisites**

- Docker Desktop (Docker Engine + Docker Compose v2)

**2. Environment setup**

Copy the example environment file and adjust values if needed:

```bash
cp .env.example .env
```

**3. Start the stack**

```bash
docker compose up --build
```

Add `-d` to run in the background:

```bash
docker compose up --build -d
```

- Backend: http://localhost:8000/health
- Frontend: http://localhost:3000

**4. Check service status**

```bash
docker compose ps
```

All services (`postgres`, `redis`, `backend`, `worker`, `frontend`) should be
`Up` (postgres/redis show `healthy` once their healthchecks pass).

**5. View logs**

```bash
docker compose logs -f
```

Or for a single service:

```bash
docker compose logs -f backend
```

**6. Rebuild after dependency changes**

```bash
docker compose up --build
```

**7. Stop the stack**

```bash
docker compose down
```

This stops and removes the containers but keeps the named volumes
(`postgres_data`, `redis_data`), so database data persists across restarts.
Only add `-v` if you intentionally want to wipe that data.

**8. Run backend tests**

```bash
docker compose exec backend pytest
```

### Option B — Run services individually

Backend:

```bash
cd backend
python -m venv .venv
./.venv/Scripts/activate       # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## How to Run Tests

Backend:

```bash
cd backend
pytest
```

Frontend (build check):

```bash
cd frontend
npm run build
npm run lint
```

## Git Workflow

```
main → develop → feature/*
```

- `main` is protected and never committed to directly.
- All work happens on `feature/*` branches created from `develop`.
- Feature branches must have a clean, fully committed working tree before
  review/merge.
- No force pushes, no direct merges to `main`.

## Environment Configuration

Copy `.env.example` to `.env` and fill in local values. Never commit a `.env`
file with real secrets — see `CLAUDE.md` for the full security policy.
