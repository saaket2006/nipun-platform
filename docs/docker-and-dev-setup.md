# Docker, Local Development, Testing & Dependency Setup

This guide covers reproducible local development, containerized execution, isolated database testing, CI checks, and dependency management for **Nipun**.

> **Safety rule:** Local Docker Compose services and CI jobs run exclusively against ephemeral local PostgreSQL and Redis containers. Never point local containers, test scripts, or Compose defaults at production **Neon** or **Supabase** databases.

---

## 1. Quick Start with Docker Compose

### Prerequisites
- Docker Engine / Docker Desktop with **Docker Compose v2+** (v2.24+ recommended for optional `env_file` support)
- Optional: `.env` copied from `.env.example` (never commit `.env`)

### Start the core stack (`postgres`, `redis`, `backend`, `frontend`)
```bash
# Optional: create local env overrides
cp .env.example .env

# Build and start core services
docker compose up --build
```

All published ports bind to `127.0.0.1` only:

| Service | Image / Build | Local URL | Purpose |
| :--- | :--- | :--- | :--- |
| `frontend` | `nginx:1.27-alpine` | `http://localhost:8085` | Serves `./frontend` read-only with hash-route compatibility |
| `backend` | Multi-stage `Dockerfile` | `http://localhost:8000` | FastAPI API served via Gunicorn + `UvicornWorker` |
| `postgres` | `postgres:16-alpine` | `127.0.0.1:5432` | Local development/integration PostgreSQL |
| `redis` | `redis:7-alpine` | `127.0.0.1:6379` | Cache/queue (`db 0`) and rate limiting (`db 1`) with `noeviction` |

> **Why `noeviction` on Redis?** Redis backs both rate-limit counters and optional queued background tasks. Using `maxmemory-policy noeviction` prevents silent eviction of rate-limit state or in-flight task notifications.

### Apply Alembic migrations against local PostgreSQL
```bash
docker compose --profile migrate run --rm migrate
```

### Start the background screening worker (profile-gated)
The `worker` service is behind the `worker` Compose profile so `docker compose up` stays clean until `backend/worker.py` is merged:
```bash
docker compose --profile worker up --build
```
The worker runs `python -m backend.worker`, sharing the same image, PostgreSQL URL, Redis URL, and persistent `backend_logs` volume as `backend`.

### Useful Compose commands
```bash
# Validate Compose YAML (base and all optional profiles)
docker compose config -q
docker compose --profile worker --profile migrate config -q

# View backend health and logs
docker compose ps
docker compose logs -f backend

# Stop services (keep persistent volumes)
docker compose down

# Stop services and wipe local Postgres/Redis/log volumes
docker compose down -v
```

---

## 2. Production `Dockerfile` Design

The root [`Dockerfile`](../Dockerfile) uses a two-stage `python:3.11-slim` build:

1. **`builder` stage**: Installs `build-essential` and `libpq-dev`, creates `/opt/venv`, and installs pinned packages from `requirements.txt` (including the `en_core_web_sm-3.8.0` spaCy wheel).
2. **`runtime` stage**:
   - Contains only `libpq5`, `/opt/venv`, `backend/`, `alembic/`, `alembic.ini`, and `knowledge_base/`.
   - Runs as non-root system user `nipun` (UID/GID `10001`).
   - Pre-creates `/app/backend/logs` owned by `nipun` so rotating file logging works without root privileges.
   - Embeds **zero** secrets or `.env` files (`.dockerignore` blocks `.env`, `.env.*`, keys, credentials JSONs, tests, docs, and frontend assets).
   - Uses a stdlib Python `HEALTHCHECK` against `http://127.0.0.1:${PORT}${HEALTHCHECK_PATH}` (defaults to `/health`).
   - Defaults to `WEB_CONCURRENCY=2` in containers; production `Procfile` deployments on Render use `-w 4`.

Build and smoke-check locally:
```bash
docker build --tag nipun-backend:local .
docker run --rm --entrypoint id nipun-backend:local -u   # prints 10001 (non-root)
```

---

## 3. Local Development Without Docker

```bash
python -m venv venv
# Windows PowerShell:
venv\Scripts\activate
# macOS / Linux:
source venv/bin/activate

pip install -r requirements.txt -r requirements-dev.txt
```

Run backend and frontend locally:
```bash
# Terminal 1: FastAPI API (http://127.0.0.1:8000)
python -m uvicorn backend.main:app --reload

# Terminal 2: Static frontend (http://localhost:8085)
python -m http.server 8085 --bind 127.0.0.1 --directory frontend
```

Compile Tailwind CSS whenever frontend classes change:
```bash
npm ci
npm run build:css
```

---

## 4. Database Setup & Isolated Neon Test Database

Nipun uses two database URL variables (already configured in `backend/database/database.py` and `alembic/env.py`):

- **`DATABASE_URL`**: Pooled PostgreSQL URL for runtime traffic (e.g., Neon `-pooler` endpoint or local Postgres). Tuned via `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `DB_CONNECT_TIMEOUT`, and optional `DB_SSLMODE`.
- **`DIRECT_DATABASE_URL`**: Direct (unpooled) PostgreSQL URL for Alembic DDL migrations and admin tasks. Falls back to `DATABASE_URL` when unset.

Current Alembic baseline head: **`4a9b2c1d5e31`**. Always verify a single head before migrating:
```bash
alembic heads
alembic upgrade head
alembic current
```

### Running against an isolated Neon test database (never prod)
1. Provision a dedicated Neon **test branch** or separate test database (never copy production connection strings into test vars).
2. Export the isolated test URLs only in your shell or local `.env`:
   - `NEON_TEST_DATABASE_URL` (pooled test endpoint)
   - `NEON_TEST_DIRECT_DATABASE_URL` (direct test endpoint)
3. To run Alembic migrations or opt-in live schema verification tests against the isolated test DB:
   ```bash
   # Pass test URLs explicitly for the single command
   DATABASE_URL="$NEON_TEST_DATABASE_URL" \
   DIRECT_DATABASE_URL="$NEON_TEST_DIRECT_DATABASE_URL" \
   alembic upgrade head

   DATABASE_URL="$NEON_TEST_DATABASE_URL" \
   RUN_LIVE_DB_TESTS=1 \
   pytest backend/tests/test_recruiter.py -k test_live_schema_verification
   ```
4. Leave `RUN_LIVE_DB_TESTS=0` for normal development and CI so unit tests use isolated SQLite/mock fixtures or ephemeral CI PostgreSQL.

---

## 5. Health, Readiness, Logging & Monitoring

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `LOG_FORMAT` | `text` | Set `json` for structured production logs; `text` for readable dev logs |
| `HEALTHCHECK_PATH` | `/health` | Container liveness probe; switch to `/ready` once the readiness router (`backend/routers/health.py`) is wired into `backend/main.py` |
| `READY_CHECK_TIMEOUT_SECONDS` | `2.0` | Bounded timeout for DB/Redis checks on `/ready` |
| `REDIS_URL` | `""` | Optional shared Redis URI (`redis://host:6379/0`) for cache and task queue |
| `RATE_LIMIT_STORAGE_URI` | `memory://` | Use Redis (`redis://host:6379/1`) for shared rate limits across Gunicorn workers |
| `SENTRY_DSN` | `""` | Optional error monitoring DSN; leave empty to disable (no-op) |
| `SENTRY_ENVIRONMENT` | `development` | Environment label reported to Sentry when enabled |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.0` | Tracing sample rate (`0.0` disables performance tracing) |

---

## 6. Running Tests & Coverage

### Backend and static frontend tests (with coverage baseline)
```bash
DEBUG=true RUN_LIVE_DB_TESTS=0 \
  pytest -m "not browser" --cov=backend --cov-report=term-missing tests/ backend/tests/
```
CI uploads `coverage.xml` as an artifact (`backend-coverage-xml`) without an arbitrary `--cov-fail-under` gate so coverage starts from an honest baseline.

### Playwright browser tests
```bash
python -m playwright install --with-deps chromium
python -m playwright install msedge
python -m playwright install chrome

# In terminal 1:
python -m http.server 8085 --bind 127.0.0.1 --directory frontend

# In terminal 2 (Linux headless runners may need xvfb-run for tests omitting headless=True):
pytest -m browser tests/
```

> **Known test caveat:** Several existing `@pytest.mark.browser` tests launch `channel="msedge"` or `channel="chrome"` explicitly (and `tests/test_confirm_password.py` omits `headless=True` in one test). CI installs `msedge` + `chrome` and runs under `xvfb-run` so these tests remain runnable without modifying `tests/`. A future cleanup should move browser launches into a shared fixture defaulting to bundled Chromium.

---

## 7. Dependency Management & `uv.lock` Evaluation

### Decision: Keep `requirements.txt` + `requirements-dev.txt` as the single source of truth

We evaluated introducing `pyproject.toml` + `uv.lock` alongside `requirements.txt` / `requirements-dev.txt` and **intentionally deferred `uv.lock`** for Wave 2A:

| Factor | `requirements*.txt` (Current) | Dual `pyproject.toml` + `uv.lock` |
| :--- | :--- | :--- |
| Source of truth | Single (`requirements.txt` + `requirements-dev.txt`) | Risk of drift between `requirements*.txt` and `uv.lock` |
| Dependabot | Native `pip` ecosystem updates `/` directly (`.github/dependabot.yml`) | Requires switching ecosystem to `uv` and regenerating lockfiles on every bump |
| `pip-audit` in CI | Works directly (`pip-audit -r requirements.txt`) | Requires extra `uv export --no-dev` step or separate audit path |
| Direct GitHub wheel URL | `en_core_web_sm-3.8.0` URL already pinned in `requirements.txt` | Requires special `tool.uv.sources` / URL hash handling |
| Version stability | Zero unintended transitive upgrades | Full lock regeneration risks bumping transitive pins |

### Recommended checklist if adopting `uv.lock` later
1. Migrate all deps from `requirements.txt` and `requirements-dev.txt` into `pyproject.toml` (`[project.dependencies]` and `[dependency-groups].dev`).
2. Generate `uv.lock` with network access and verify `en_core_web_sm` wheel URL resolution.
3. Update `.github/dependabot.yml` from `package-ecosystem: "pip"` to `uv`.
4. Update `Dockerfile` and `.github/workflows/ci.yml` to run `uv sync --frozen` and `uv export --no-dev --no-hashes -o requirements.audit.txt && pip-audit -r requirements.audit.txt`.
5. Remove or clearly mark `requirements*.txt` as generated exports so only one source of truth exists.

---

## 8. CI/CD Workflows Summary

### `.github/workflows/ci.yml`
- **`test`**: Ephemeral `postgres:16-alpine` + `redis:7-alpine` services, `pip check`, single Alembic head verification + `alembic upgrade head`, `pytest -m "not browser"` with `pytest-cov` XML artifact upload.
- **`playwright`**: Serves `./frontend` on `127.0.0.1:8085`, installs Playwright Chromium/Edge/Chrome, runs `pytest -m browser tests/` under `xvfb-run`.
- **`docker-smoke`**: Runs `docker compose config -q` (base + profiles), builds `Dockerfile`, verifies non-root runtime UID (`!= 0`), starts container with `DEBUG=true`, and probes `/health`.
- **`secret-scan`**: Gitleaks full-history scan (`.gitleaks.toml`).
- **`dependency-audit`**: `pip-audit -r requirements.txt` and `npm audit --audit-level=high`.

### `.github/workflows/frontend-build-deploy.yml`
- Builds and verifies `frontend/assets/css/tailwind.min.css` on every branch push.
- Deploys to Firebase Hosting only on `refs/heads/main`.
- Cancels superseded runs on feature branches, while never cancelling an in-flight `main` deploy.

---

## 9. Security Reminders
- Never commit `.env`, service account JSONs, private keys, or live connection strings.
- Keep `pre-commit run gitleaks --all-files` enabled locally (see `.pre-commit-config.yaml`).
- Keep `DEBUG=False` and configure a shared Redis `RATE_LIMIT_STORAGE_URI` in multi-worker production deployments.
