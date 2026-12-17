import importlib
import logging
import pytest

import backend.config
import backend.database.database as database_module


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def capture_db_logs():
    logger = logging.getLogger("resume_screener")
    handler = _ListHandler()
    logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        logger.removeHandler(handler)


@pytest.fixture
def reload_database_with_url(monkeypatch):
    def _reload(url: str):
        monkeypatch.setattr(backend.config.settings, "DATABASE_URL", url)
        return importlib.reload(database_module)

    yield _reload

    # Restore clean module state for any subsequent tests
    monkeypatch.undo()
    importlib.reload(database_module)


@pytest.mark.parametrize(
    "invalid_url,forbidden_tokens",
    [
        (
            "mysql://synthetic_user:supersecret@db.internal.example/appdb",
            [
                "mysql://synthetic_user:supersecret@db.internal.example/appdb",
                "mysql://",
                "synthetic_user",
                "supersecret",
                "db.internal.example",
                "appdb",
            ],
        ),
        (
            "sqlite:///synthetic_user:supersecret@local.internal/app.db",
            [
                "sqlite:///synthetic_user:supersecret@local.internal/app.db",
                "sqlite://",
                "synthetic_user",
                "supersecret",
                "local.internal",
            ],
        ),
    ],
)
def test_invalid_database_url_rejected_without_leaking_credentials(
    invalid_url, forbidden_tokens, capture_db_logs, reload_database_with_url
):
    with pytest.raises(ValueError) as exc_info:
        reload_database_with_url(invalid_url)

    assert "supersecret" not in str(exc_info.value)
    assert invalid_url not in str(exc_info.value)

    critical_messages = [
        r.getMessage() for r in capture_db_logs if r.levelno == logging.CRITICAL
    ]
    assert critical_messages, "Expected a CRITICAL diagnostic log for invalid DATABASE_URL"
    assert any(
        "Startup Configuration Failed" in msg and "PostgreSQL" in msg
        for msg in critical_messages
    )

    all_logs = "\n".join(r.getMessage() for r in capture_db_logs)
    for token in forbidden_tokens:
        assert token not in all_logs


def test_malformed_postgres_url_rejected_without_leaking_credentials(
    capture_db_logs, reload_database_with_url
):
    malformed_url = (
        "postgresql://synthetic_user:supersecret@db.internal.example:badport/appdb"
    )

    with pytest.raises(ValueError) as exc_info:
        reload_database_with_url(malformed_url)

    assert "supersecret" not in str(exc_info.value)
    assert malformed_url not in str(exc_info.value)

    critical_messages = [
        r.getMessage() for r in capture_db_logs if r.levelno == logging.CRITICAL
    ]
    assert critical_messages
    assert any("Startup Configuration Failed" in msg for msg in critical_messages)

    all_logs = "\n".join(r.getMessage() for r in capture_db_logs)
    for token in (
        malformed_url,
        "synthetic_user",
        "supersecret",
        "db.internal.example",
        "badport",
        "appdb",
    ):
        assert token not in all_logs


def test_check_db_connection_redacts_credentials_in_error_logs(
    monkeypatch, capture_db_logs
):
    def _failing_connect():
        raise RuntimeError(
            "could not connect to postgresql://synthetic_user:supersecret@db.internal.example:5432/appdb"
        )

    monkeypatch.setattr(database_module.engine, "connect", _failing_connect)

    result = database_module.check_db_connection()

    assert result is False
    error_messages = [
        r.getMessage() for r in capture_db_logs if r.levelno == logging.ERROR
    ]
    assert error_messages
    assert any("Database connection check failed" in msg for msg in error_messages)

    all_logs = "\n".join(error_messages)
    assert "supersecret" not in all_logs
    assert "synthetic_user" not in all_logs
    assert "***@" in all_logs


def test_legacy_postgres_scheme_normalized_and_accepted(
    capture_db_logs, reload_database_with_url
):
    legacy_url = "postgres://synthetic_user:supersecret@db.internal.example:5432/appdb"
    mod = reload_database_with_url(legacy_url)

    assert mod.DATABASE_URL.startswith("postgresql://")
    critical_messages = [
        r.getMessage() for r in capture_db_logs if r.levelno >= logging.ERROR
    ]
    assert not critical_messages
