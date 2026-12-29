# Nipun AI Resume Screener & Ranking System — High-Level Architecture

## System Overview
Nipun is an AI-powered resume screening, ranking, and talent evaluation platform with distinct workflows for Recruiters and Candidates.

```mermaid
graph TD
    Client["Frontend SPA (HTML5/Vanilla JS/Tailwind)"]
    FirebaseAuth["Firebase Authentication (Client & Admin SDK)"]
    FastAPI["FastAPI Backend Server (REST API)"]
    PostgreSQL["Supabase PostgreSQL Database"]
    MLPipeline["AI Scoring & NLP Pipeline"]

    Client -->|User Auth & ID Token| FirebaseAuth
    Client -->|Bearer Token + HTTPS API Requests| FastAPI
    FastAPI -->|Token Verification| FirebaseAuth
    FastAPI -->|Relational Data & Screening Persistence| PostgreSQL
    FastAPI -->|Parse, Score, Rank Resumes| MLPipeline
```

---

## Major Components & Services

1. **Frontend Client Application**
   - Single Page Application (SPA) built using semantic HTML5, Vanilla JavaScript modules, and Tailwind CSS.
   - Distinct role-based interfaces:
     - **Recruiter Workspace**: Multi-resume batch screening, scoring profile selection, job description library management, candidate quick-view analysis, profile editing, and screening task history with sanitized candidate metrics.
     - **Candidate Workspace**: Resume versioning (`V1`, `V2`...), target-role chronological progression tracking with circular score nodes and consecutive delta badges, side-by-side version comparison (`/api/candidate/resumes/compare`), single-resume optimization against job descriptions, ATS scoring, Explainable AI evaluation snapshot modal, and targeted remediation recommendations.
   - **Shared Design System & Themes**: Ledger-inspired semantic tokens (`Schibsted Grotesk` + self-hosted fallbacks), Light/Dark/System theme switching with `localStorage` persistence and zero-FOUC `<head>` bootstrap across all four entrypoints (`index.html`, `candidate.html`, `recruiter.html`, `onboarding.html`), plus an illustrative sample-data Screening Ledger demo on the landing page.
   - Hosted on Firebase Hosting.

2. **Backend API Service**
   - Built on FastAPI (Python 3.11), served via Gunicorn/Uvicorn workers.
   - Exposes RESTful endpoints for authentication verification, onboarding, recruiter workflows, candidate analysis, and screening history.
   - Enforces browser security headers, `DEBUG`-gated API documentation, configurable rate limiting (in-memory in development or shared Redis-compatible storage for multi-worker production), PII-masked security event logging, role-based authorization, and user resource isolation.
   - **Observability, Readiness & Resilience**: Structured logging (`LOG_FORMAT=text|json`) with validated `X-Request-ID` correlation propagation, PII/credential redaction, optional PII-scrubbed error monitoring (`SENTRY_DSN`), static liveness (`GET /health`), and bounded-timeout dependency readiness (`GET /ready`).
   - **Caching, Idempotency & Background Worker**: Optional Redis-backed dashboard/list caching with user/role isolation and explicit write invalidation, SHA-256 request idempotency protection, and durable `ScreeningTask` background processing (`python -m backend.worker`, Redis queue or direct PostgreSQL polling).
   - Hosted on Render.

3. **AI / NLP Analysis & Scoring Pipeline**
   - Modular multi-stage processing pipeline for candidate resumes:
     - **Document Validation & Text Extraction**: Bounded in-memory upload handling with PDF/DOCX file-signature and OOXML structure validation, parser resource limits, and text extraction (`pypdf` / `python-docx`).
     - **NLP Preprocessing & Skill Extraction**: spaCy entity recognition and canonical skill ontology matching.
     - **Scoring & Ranking Engine**: Weighted hybrid scoring (skill match, semantic similarity, experience tenure, education, projects) driven by configurable scoring profiles.
     - **Explainable AI (XAI)**: Grounded evaluation powered by Google Gemini API (with ordered multi-model resilience: `gemini-2.5-flash-lite` as primary, falling back to `gemini-flash-latest`, `gemini-2.5-flash`, OpenAI fallback for recommendation enhancement, and deterministic rule-based fallback). Wraps untrusted resume/JD inputs in delimiters, validates structured AI outputs against strict schema/length bounds, and produces grounded alignment summaries, key strengths, skill gaps, and component scoring rationales.
     - **Resume Improvement Recommendations**: Targeted actionable recommendations with estimated ATS score gains, resolved status lifecycle, and candidate acceptance tracking.

---

## Primary Data Stores

- **Managed PostgreSQL (Neon PostgreSQL active in production; Supabase retained temporarily for recovery)**
  - Runtime traffic uses pooled `DATABASE_URL` with configurable SQLAlchemy QueuePool tuning (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `DB_CONNECT_TIMEOUT`, and optional `DB_SSLMODE`).
  - Alembic DDL migrations resolve `DIRECT_DATABASE_URL` when set (falling back to `DATABASE_URL`) using `NullPool`.
  - **`users`**: User identity, role (`RECRUITER`, `CANDIDATE`, `UNASSIGNED`), Firebase UID, display name, and profile completion status.
  - **`recruiter_profiles`** & **`candidate_profiles`**: Role-specific profile attributes (company details, domain focus, career status).
  - **`job_descriptions`**: Saved job descriptions created by recruiters.
  - **`job_description_snapshots`**: Immutable JD snapshots linked to screening tasks and scan results to preserve historical evaluation context.
  - **`scoring_profiles`**: Configurable evaluation weight profiles for distinct roles and experience levels.
  - **`screening_tasks`**: Recruiter-scoped history records storing completed screening run metadata (timestamp, job role, complete job description, resume count, and sanitized candidate ranking metrics).
  - **`resumes`** & **`scan_results`**: Normalized resume records and candidate scan results.
  - **`password_reset_tokens`**: Short-lived hashed tokens supporting password reset verification and expiry.

---

## Authentication & Authorization Boundaries

- **Identity Provider**: Firebase Authentication is the single source of truth for user credentials, email/password, and Google OAuth login.
- **Backend Verification**: Every protected backend endpoint validates incoming `Authorization: Bearer <token>` headers via the Firebase Admin SDK.
- **Role Enforcement & Data Isolation**:
  - Backend dependencies (`require_recruiter`, `require_candidate`) enforce role boundaries.
  - Recruiter screening history, library job descriptions, and profile data strictly enforce ownership (`resource.recruiter_id == current_user.id` or `resource.owner_id == current_user.id`), preventing unauthorized cross-user data access.

---

## Deployment & CI/CD Boundaries

- **Frontend**: Static web assets deployed to **Firebase Hosting** with global browser security headers and report-only Content Security Policy.
- **Backend**: Containerized/WSGI FastAPI application running on **Render**.
- **Database**: Cloud-managed PostgreSQL hosted on **Supabase**.
- **Containerization & Local Dev**: Multi-stage non-root `Dockerfile` and `docker-compose.yml` providing local `postgres`, `redis`, `backend`, `frontend`, and profile-gated `worker`/`migrate` services (see `docs/docker-and-dev-setup.md`).
- **CI/CD & Supply Chain**: GitHub Actions workflows running pytest (with Postgres/Redis services, Alembic migration check, and `pytest-cov` baseline), Playwright browser tests, Docker build smoke checks, Gitleaks secret scanning, `pip-audit` / `npm audit` dependency auditing, Tailwind CSS builds, and Firebase Hosting deployments, supported by Dependabot.
