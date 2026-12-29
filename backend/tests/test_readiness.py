import logging
import sys
import time
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from backend.database import database as database_module
from backend.routers import health as health_router


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def capture_health_logs():
    app_logger = logging.getLogger("resume_screener")
    prev_disabled = app_logger.disabled
    prev_level = app_logger.level
    app_logger.disabled = False
    if prev_level == logging.NOTSET or prev_level > logging.WARNING:
        app_logger.setLevel(logging.INFO)
    handler = _ListHandler()
    app_logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        app_logger.removeHandler(handler)
        app_logger.disabled = prev_disabled
        app_logger.setLevel(prev_level)


@pytest.fixture
def healthy_sqlite_engine(monkeypatch):
    sqlite_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    monkeypatch.setattr(database_module, "engine", sqlite_engine)
    try:
        yield sqlite_engine
    finally:
        sqlite_engine.dispose()


@pytest.fixture
def ready_client():
    app = FastAPI()
    app.include_router(health_router.router)
    with TestClient(app) as client:
        yield client


def test_ready_returns_200_when_db_ok_and_redis_unconfigured(
    monkeypatch, healthy_sqlite_engine, ready_client
):
    monkeypatch.setattr(health_router.settings, "REDIS_URL", "", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    resp = ready_client.get("/ready")
    assert resp.status_code == 200
    assert resp.headers.get("Cache-Control") == "no-store"
    assert resp.json() == {
        "status": "ready",
        "checks": {
            "database": "ok",
            "redis": "not_configured",
        },
    }

    head_resp = ready_client.head("/ready")
    assert head_resp.status_code == 200


def test_ready_returns_503_on_db_failure_without_leaking_internals(
    monkeypatch, ready_client, capture_health_logs
):
    monkeypatch.setattr(health_router.settings, "REDIS_URL", "", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    secret_url = "postgresql://dbuser:supersecretpass@internal-pg.example:5432/nipun_prod"

    def _failing_connect():
        raise RuntimeError(f"could not connect to {secret_url}")

    monkeypatch.setattr(database_module.engine, "connect", _failing_connect)

    resp = ready_client.get("/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "checks": {
            "database": "unavailable",
            "redis": "not_configured",
        },
    }

    body_text = resp.text
    for forbidden in (
        secret_url,
        "dbuser",
        "supersecretpass",
        "internal-pg.example",
        "RuntimeError",
        "Traceback",
    ):
        assert forbidden not in body_text

    log_text = "\n".join(r.getMessage() for r in capture_health_logs)
    assert "component=database status=unavailable error_type=RuntimeError" in log_text
    for forbidden in (secret_url, "dbuser", "supersecretpass", "internal-pg.example"):
        assert forbidden not in log_text


def test_ready_returns_503_on_db_timeout(monkeypatch, ready_client):
    monkeypatch.setattr(health_router.settings, "REDIS_URL", "", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("READY_CHECK_TIMEOUT_SECONDS", "0.1")
    monkeypatch.setattr(health_router.settings, "READY_CHECK_TIMEOUT_SECONDS", 0.1, raising=False)

    def _slow_connect():
        time.sleep(0.4)
        raise AssertionError("Should have timed out before returning")

    monkeypatch.setattr(database_module.engine, "connect", _slow_connect)

    start = time.perf_counter()
    resp = ready_client.get("/ready")
    elapsed = time.perf_counter() - start

    assert resp.status_code == 503
    assert elapsed < 1.0
    assert resp.json() == {
        "status": "not_ready",
        "checks": {
            "database": "timeout",
            "redis": "not_configured",
        },
    }


def test_ready_checks_optional_redis_when_configured(
    monkeypatch, healthy_sqlite_engine, ready_client, capture_health_logs
):
    closed = {"count": 0}
    captured_kwargs = {}

    class _FakeRedisClient:
        def __init__(self, healthy: bool):
            self._healthy = healthy

        def ping(self):
            return self._healthy

        def close(self):
            closed["count"] += 1

    def _make_fake_redis_module(healthy: bool):
        def _from_url(url, **kwargs):
            captured_kwargs.update({"url": url, **kwargs})
            return _FakeRedisClient(healthy)

        return types.SimpleNamespace(from_url=_from_url)

    secret_redis_url = "redis://default:redis_secret@redis.internal:6379/0"
    monkeypatch.setenv("REDIS_URL", secret_redis_url)
    monkeypatch.setattr(health_router.settings, "REDIS_URL", secret_redis_url, raising=False)
    monkeypatch.setenv("READY_CHECK_TIMEOUT_SECONDS", "0.5")
    monkeypatch.setattr(health_router.settings, "READY_CHECK_TIMEOUT_SECONDS", 0.5, raising=False)
    monkeypatch.setitem(sys.modules, "redis", _make_fake_redis_module(True))

    ok_resp = ready_client.get("/ready")
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {
        "status": "ready",
        "checks": {
            "database": "ok",
            "redis": "ok",
        },
    }
    assert captured_kwargs["socket_connect_timeout"] == 0.5
    assert captured_kwargs["socket_timeout"] == 0.5
    assert closed["count"] == 1

    # Unhealthy Redis returns 503 with zero URL/credential leak
    monkeypatch.setitem(sys.modules, "redis", _make_fake_redis_module(False))
    bad_resp = ready_client.get("/ready")
    assert bad_resp.status_code == 503
    assert bad_resp.json() == {
        "status": "not_ready",
        "checks": {
            "database": "ok",
            "redis": "unavailable",
        },
    }
    assert "redis_secret" not in bad_resp.text
    assert "redis.internal" not in bad_resp.text
    assert closed["count"] == 2

    # Redis exception never leaks credentials in HTTP body or logs
    def _exploding_from_url(url, **kwargs):
        raise RuntimeError(f"failed connecting to {url}")

    monkeypatch.setitem(sys.modules, "redis", types.SimpleNamespace(from_url=_exploding_from_url))
    err_resp = ready_client.get("/ready")
    assert err_resp.status_code == 503
    assert "redis_secret" not in err_resp.text
    log_text = "\n".join(r.getMessage() for r in capture_health_logs)
    assert "redis_secret" not in log_text
    assert "redis.internal" not in log_text
