import importlib
import logging
import pytest
from fastapi.testclient import TestClient

import backend.config
import backend.limiter
import backend.logging_config
import backend.main


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def capture_app_logs():
    app_logger = logging.getLogger("resume_screener")
    prev_level = app_logger.level
    prev_disabled = app_logger.disabled
    app_logger.disabled = False
    app_logger.setLevel(logging.INFO)
    handler = _ListHandler()
    app_logger.addHandler(handler)
    if backend.limiter.logger is not app_logger:
        backend.limiter.logger.disabled = False
        backend.limiter.logger.setLevel(logging.INFO)
        backend.limiter.logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        app_logger.removeHandler(handler)
        if backend.limiter.logger is not app_logger:
            backend.limiter.logger.removeHandler(handler)
        app_logger.setLevel(prev_level)
        app_logger.disabled = prev_disabled


def test_rate_limit_storage_uri_config_defaults_and_override(monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_STORAGE_URI", raising=False)
    assert backend.config.Settings().RATE_LIMIT_STORAGE_URI == "memory://"

    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", "   ")
    assert backend.config.Settings().RATE_LIMIT_STORAGE_URI == "memory://"

    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", "redis://localhost:6379/0")
    assert backend.config.Settings().RATE_LIMIT_STORAGE_URI == "redis://localhost:6379/0"


def test_create_limiter_invalid_storage_uri_falls_back_in_debug_without_leaking_credentials(
    monkeypatch, capture_app_logs
):
    monkeypatch.setattr(backend.limiter.settings, "DEBUG", True)
    secret_uri = "invalid://ratelimit_user:TopSecretPass99@redis.internal.example:6379/0"
    fallback_limiter = backend.limiter.create_limiter(secret_uri)

    assert fallback_limiter is not None
    assert fallback_limiter._storage_uri == "memory://"

    warnings = [r.getMessage() for r in capture_app_logs if r.levelno == logging.WARNING]
    assert warnings, "Expected warning when rate limiter storage initialization fails"
    joined = "\n".join(warnings)
    assert "TopSecretPass99" not in joined
    assert "ratelimit_user:TopSecretPass99" not in joined
    assert "***@redis.internal.example:6379/0" in joined


def test_create_limiter_invalid_shared_storage_fails_closed_in_prod_without_leaking_credentials(
    monkeypatch, capture_app_logs
):
    monkeypatch.setattr(backend.limiter.settings, "DEBUG", False)
    secret_uri = "invalid://ratelimit_user:TopSecretPass99@redis.internal.example:6379/0"

    with pytest.raises(RuntimeError) as exc_info:
        backend.limiter.create_limiter(secret_uri)

    assert "TopSecretPass99" not in str(exc_info.value)
    criticals = [r.getMessage() for r in capture_app_logs if r.levelno == logging.CRITICAL]
    assert criticals, "Expected critical log when production shared storage fails"
    joined = "\n".join(criticals)
    assert "TopSecretPass99" not in joined
    assert "***@redis.internal.example:6379/0" in joined


def test_main_logs_startup_warning_when_prod_uses_memory_storage(
    monkeypatch, capture_app_logs
):
    monkeypatch.setenv("DEBUG", "False")
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", "memory://")
    monkeypatch.setattr(backend.logging_config, "setup_logging", lambda *a, **kw: None)
    try:
        importlib.reload(backend.config)
        importlib.reload(backend.limiter)
        importlib.reload(backend.main)

        warnings = [r.getMessage() for r in capture_app_logs if r.levelno == logging.WARNING]
        assert any(
            "RATE_LIMIT_STORAGE_URI is set to 'memory://'" in msg and "Gunicorn" in msg
            for msg in warnings
        )
    finally:
        monkeypatch.delenv("RATE_LIMIT_STORAGE_URI", raising=False)
        monkeypatch.setenv("DEBUG", "True")
        importlib.reload(backend.config)
        importlib.reload(backend.limiter)
        importlib.reload(backend.main)


def test_rate_limit_enforces_http_429_and_logs_security_event(
    db_session, capture_app_logs
):
    import backend.routers.auth as auth_router

    backend.limiter.limiter._storage.reset()
    backend.main.app.dependency_overrides[auth_router.get_db] = lambda: db_session
    try:
        with TestClient(backend.main.app) as client:
            for i in range(5):
                resp = client.post(
                    "/api/auth/forgot-password",
                    json={"email": f"user{i}@example.com"},
                )
                assert resp.status_code == 200

            blocked = client.post(
                "/api/auth/forgot-password",
                json={"email": "user5@example.com"},
            )
            assert blocked.status_code == 429
    finally:
        backend.main.app.dependency_overrides.clear()
        backend.limiter.limiter._storage.reset()

    messages = [r.getMessage() for r in capture_app_logs]
    assert any("SECURITY_EVENT event=rate_limit_exceeded" in msg for msg in messages)
