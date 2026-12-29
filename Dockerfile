# ==============================================================================
# Nipun Backend API - Multi-Stage Production Dockerfile
# ==============================================================================
# - Stage 1 (builder): installs pinned Python dependencies into /opt/venv
#   (including the spaCy en_core_web_sm wheel from requirements.txt).
# - Stage 2 (runtime): minimal slim image running as non-root user `nipun`.
# - Zero embedded secrets; runtime configuration is injected via env vars.

# ------------------------------------------------------------------------------
# Stage 1: Dependency builder
# ------------------------------------------------------------------------------
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip \
    && pip install -r /tmp/requirements.txt

# ------------------------------------------------------------------------------
# Stage 2: Minimal non-root runtime
# ------------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8000 \
    WEB_CONCURRENCY=2 \
    HEALTHCHECK_PATH=/health

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 nipun \
    && useradd --system --uid 10001 --gid nipun --create-home --home-dir /home/nipun nipun

WORKDIR /app

# Copy isolated virtualenv from builder
COPY --from=builder /opt/venv /opt/venv

# Copy application source, migrations, and static skill knowledge base
COPY --chown=nipun:nipun backend ./backend
COPY --chown=nipun:nipun alembic ./alembic
COPY --chown=nipun:nipun alembic.ini ./alembic.ini
COPY --chown=nipun:nipun knowledge_base ./knowledge_base

# Ensure rotating log directory exists and is writable by non-root user
RUN mkdir -p /app/backend/logs && chown -R nipun:nipun /app/backend/logs

USER nipun

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.getenv('PORT', '8000'); path = os.getenv('HEALTHCHECK_PATH', '/health'); urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=3)" || exit 1

CMD ["sh", "-c", "exec gunicorn -w ${WEB_CONCURRENCY:-2} -k uvicorn.workers.UvicornWorker backend.main:app -b 0.0.0.0:${PORT:-8000}"]
