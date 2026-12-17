import os
import pytest
from unittest.mock import patch

def test_cors_origins_prod(monkeypatch):
    monkeypatch.setenv("DEBUG", "False")
    monkeypatch.setenv("ALLOWED_ORIGINS", "")

    # Reload settings module to re-evaluate module level variables
    import importlib
    import backend.config
    importlib.reload(backend.config)

    settings = backend.config.Settings()

    assert "http://localhost:3000" not in settings.ALLOWED_ORIGINS
    assert "https://nipun-platform.web.app" in settings.ALLOWED_ORIGINS

def test_cors_origins_dev(monkeypatch):
    monkeypatch.setenv("DEBUG", "True")
    monkeypatch.setenv("ALLOWED_ORIGINS", "")

    # Reload settings module
    import importlib
    import backend.config
    importlib.reload(backend.config)

    settings = backend.config.Settings()

    assert "http://localhost:3000" in settings.ALLOWED_ORIGINS
    assert "https://nipun-platform.web.app" in settings.ALLOWED_ORIGINS

def test_cors_origins_custom(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://test.com, http://example.com")

    # Reload settings module
    import importlib
    import backend.config
    importlib.reload(backend.config)

    settings = backend.config.Settings()

    assert settings.ALLOWED_ORIGINS == ["http://test.com", "http://example.com"]


def test_jwt_secret_empty_raises_runtime_error(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "")

    import importlib
    import backend.config
    importlib.reload(backend.config)

    settings = backend.config.Settings()
    with pytest.raises(RuntimeError, match="JWT_SECRET is not configured"):
        _ = settings.JWT_SECRET


def test_jwt_secret_configured_returns_value(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "super-secret-test-key")

    import importlib
    import backend.config
    importlib.reload(backend.config)

    settings = backend.config.Settings()
    assert settings.JWT_SECRET == "super-secret-test-key"


def test_jwt_secret_whitespace_only_raises_runtime_error(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "   ")

    from backend.config import Settings

    settings = Settings()
    with pytest.raises(RuntimeError, match="JWT_SECRET is not configured"):
        _ = settings.JWT_SECRET


def test_legacy_firebase_origins_removed(monkeypatch):
    monkeypatch.setenv("DEBUG", "True")
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)

    from backend.config import Settings

    settings = Settings()
    assert "https://ai-resume-screener-69d23.web.app" not in settings.ALLOWED_ORIGINS
    assert "https://ai-resume-screener-69d23.firebaseapp.com" not in settings.ALLOWED_ORIGINS
    assert "https://nipun-platform.web.app" in settings.ALLOWED_ORIGINS
    assert "https://nipun-platform.firebaseapp.com" in settings.ALLOWED_ORIGINS


def test_debug_defaults_false_and_parses_truthy(monkeypatch):
    from backend.config import Settings

    monkeypatch.delenv("DEBUG", raising=False)
    assert Settings().DEBUG is False

    for val in ("true", "True", "1", "yes", "YES"):
        monkeypatch.setenv("DEBUG", val)
        assert Settings().DEBUG is True

    for val in ("false", "False", "0", "no"):
        monkeypatch.setenv("DEBUG", val)
        assert Settings().DEBUG is False


def test_settings_defaults_and_types(monkeypatch):
    from backend.config import Settings

    for var in (
        "API_TITLE", "DEBUG", "ALLOWED_ORIGINS", "RATE_LIMIT", "MAX_FILE_SIZE",
        "ALLOWED_EXTENSIONS", "LOG_LEVEL", "DATABASE_URL", "JWT_ALGORITHM",
        "JWT_EXPIRY_MINUTES", "FIREBASE_PROJECT_ID", "VITE_FIREBASE_PROJECT_ID",
        "FIREBASE_CREDENTIALS_JSON", "FIREBASE_SERVICE_ACCOUNT_KEY",
        "FIREBASE_SERVICE_ACCOUNT_KEY_PATH", "SMTP_HOST", "SMTP_PORT",
        "FRONTEND_URL", "PASSWORD_RESET_EXPIRY_MINUTES", "LOG_RESET_TOKENS",
    ):
        monkeypatch.delenv(var, raising=False)

    s = Settings()
    assert s.API_TITLE == "Nipun API"
    assert s.DEBUG is False
    assert s.RATE_LIMIT == "5/minute"
    assert s.MAX_FILE_SIZE == 5 * 1024 * 1024
    assert s.ALLOWED_EXTENSIONS == {".pdf", ".docx"}
    assert s.LOG_LEVEL == "INFO"
    assert s.JWT_ALGORITHM == "HS256"
    assert s.JWT_EXPIRY_MINUTES == 1440
    assert s.FIREBASE_PROJECT_ID == "nipun-platform"
    assert s.SMTP_HOST == "smtp.gmail.com"
    assert s.SMTP_PORT == 587
    assert s.FRONTEND_URL == "https://nipun-platform.web.app"
    assert s.PASSWORD_RESET_EXPIRY_MINUTES == 30
    assert s.LOG_RESET_TOKENS is False


def test_settings_instance_reflects_env_without_reload(monkeypatch):
    from backend.config import Settings

    monkeypatch.setenv("API_TITLE", "Custom API")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("ALLOWED_EXTENSIONS", ".pdf, .txt")
    monkeypatch.setenv("MAX_FILE_SIZE", "1048576")

    s = Settings()
    assert s.API_TITLE == "Custom API"
    assert s.LOG_LEVEL == "DEBUG"
    assert s.ALLOWED_EXTENSIONS == {".pdf", ".txt"}
    assert s.MAX_FILE_SIZE == 1048576
