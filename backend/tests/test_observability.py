import json
import logging
import sys
import types
import uuid
from contextlib import contextmanager

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.core import monitoring
from backend.logging_config import (
    CorrelationIdFilter,
    JsonLogFormatter,
    elapsed_ms,
    get_correlation_id,
    log_operation_duration,
    log_security_event,
    log_task_event,
    reset_correlation_id,
    resolve_log_format,
    set_correlation_id,
    setup_logging,
)
from backend.middleware.request_context import (
    MAX_REQUEST_ID_LENGTH,
    RequestContextMiddleware,
    resolve_request_id,
)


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
    app_logger.setLevel(logging.DEBUG)
    handler = _ListHandler()
    handler.addFilter(CorrelationIdFilter())
    app_logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        app_logger.removeHandler(handler)
        app_logger.setLevel(prev_level)


@pytest.fixture(autouse=True)
def _reset_monitoring():
    monitoring.reset_monitoring_state()
    yield
    monitoring.reset_monitoring_state()


# ---------------------------------------------------------------------------
# Logging format, correlation IDs, duration & task lifecycle helpers
# ---------------------------------------------------------------------------


def test_resolve_log_format_defaults_and_validation(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    assert resolve_log_format() == "text"
    assert resolve_log_format("JSON") == "json"
    assert resolve_log_format(" text ") == "text"
    assert resolve_log_format("yaml") == "text"

    monkeypatch.setenv("LOG_FORMAT", "json")
    assert resolve_log_format() == "json"


def test_correlation_id_context_var_and_filter():
    assert get_correlation_id() == ""
    record_without = logging.LogRecord("resume_screener", logging.INFO, __file__, 1, "hi", (), None)
    assert CorrelationIdFilter().filter(record_without) is True
    assert record_without.correlation_id == "-"

    token = set_correlation_id("req-abc-123\r\n")
    try:
        assert get_correlation_id() == "req-abc-123"
        record_with = logging.LogRecord("resume_screener", logging.INFO, __file__, 1, "hi", (), None)
        CorrelationIdFilter().filter(record_with)
        assert record_with.correlation_id == "req-abc-123"
    finally:
        reset_correlation_id(token)

    assert get_correlation_id() == ""


def test_json_log_formatter_structured_and_redacts_secrets():
    formatter = JsonLogFormatter()
    token = set_correlation_id("corr-42")
    try:
        try:
            raise RuntimeError("boom connecting to postgresql://alice:s3cr3t@db.internal:5432/prod")
        except RuntimeError:
            record = logging.LogRecord(
                "resume_screener",
                logging.ERROR,
                __file__,
                99,
                "failed postgresql://bob:pw999@host/db\nline2\x1b[31m",
                (),
                sys.exc_info(),
            )
            record.method = "POST"
            record.path = "/api/recruiter/screen"
            record.status_code = 500
            record.duration_ms = 123.45
            record.secret_token = "should-not-appear"
            CorrelationIdFilter().filter(record)
            output = formatter.format(record)
    finally:
        reset_correlation_id(token)

    data = json.loads(output)
    assert "\n" not in output
    assert data["timestamp"].endswith("Z")
    assert data["level"] == "ERROR"
    assert data["logger"] == "resume_screener"
    assert data["correlation_id"] == "corr-42"
    assert data["method"] == "POST"
    assert data["path"] == "/api/recruiter/screen"
    assert data["status_code"] == 500
    assert data["duration_ms"] == 123.45
    assert "secret_token" not in data
    assert "pw999" not in data["message"]
    assert "***@" in data["message"]
    assert "\x1b" not in data["message"]
    assert "s3cr3t" not in data["exception"]
    assert "***@" in data["exception"]


def test_setup_logging_json_and_text_modes_preserve_filter():
    setup_logging(log_level="INFO", log_format="json")
    app_logger = logging.getLogger("resume_screener")
    assert any(isinstance(h.formatter, JsonLogFormatter) for h in app_logger.handlers)
    assert all(any(isinstance(f, CorrelationIdFilter) for f in h.filters) for h in app_logger.handlers)

    setup_logging(log_level="INFO", log_format="text")
    assert all(not isinstance(h.formatter, JsonLogFormatter) for h in app_logger.handlers)
    assert all(any(isinstance(f, CorrelationIdFilter) for f in h.filters) for h in app_logger.handlers)


def test_log_operation_duration_and_task_lifecycle_helpers(capture_app_logs):
    with log_operation_duration("parse_resume", task_id=7):
        assert elapsed_ms(0.0) >= 0.0

    with pytest.raises(ValueError):
        with log_operation_duration("score_resume", task_id=8):
            raise ValueError("super-secret-resume-content@example.com")

    log_task_event(
        "screening_batch",
        "completed",
        task_id=9,
        duration_ms=42.567,
        queue_backend="db",
    )
    log_security_event("login_denied", user_id=3, email="alice@example.com", path="/api/auth/login")

    messages = [r.getMessage() for r in capture_app_logs]
    assert any("OPERATION operation=parse_resume | status=completed" in m for m in messages)
    failed_msgs = [m for m in messages if "OPERATION operation=score_resume | status=failed" in m]
    assert len(failed_msgs) == 1
    assert "error_type=ValueError" in failed_msgs[0]
    assert "super-secret-resume-content" not in failed_msgs[0]
    assert any(
        "TASK_EVENT task=screening_batch | status=completed | task_id=9 | duration_ms=42.57" in m
        for m in messages
    )
    assert any("SECURITY_EVENT event=login_denied" in m and "a***@example.com" in m for m in messages)


# ---------------------------------------------------------------------------
# RequestContextMiddleware tests
# ---------------------------------------------------------------------------


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/api/echo")
    async def echo(request: Request):
        return {
            "state_id": request.state.request_id,
            "ctx_id": get_correlation_id(),
        }

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/boom")
    async def boom():
        raise RuntimeError("secret-token-value-123")

    return app


def test_resolve_request_id_accepts_safe_and_rejects_unsafe():
    assert resolve_request_id("req_01.AB-cd") == "req_01.AB-cd"
    assert resolve_request_id("a" * MAX_REQUEST_ID_LENGTH) == "a" * MAX_REQUEST_ID_LENGTH

    for bad in (
        None,
        "",
        "   ",
        "a" * (MAX_REQUEST_ID_LENGTH + 1),
        "valid-id\n",
        "bad\r\nInjected: yes",
        "has spaces",
        "has/slash",
        "evil<script>",
        "\x1b[31mred",
    ):
        generated = resolve_request_id(bad)
        parsed = uuid.UUID(generated)
        assert parsed.version == 4


def test_request_context_middleware_echoes_and_propagates_valid_id(capture_app_logs):
    client = TestClient(_build_test_app())
    resp = client.get(
        "/api/echo?token=SUPER_SECRET_QUERY_TOKEN&email=person@example.com",
        headers={
            "X-Request-ID": "trace-123.abc",
            "Authorization": "Bearer SUPER_SECRET_BEARER_TOKEN",
        },
    )
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "trace-123.abc"
    assert resp.json() == {"state_id": "trace-123.abc", "ctx_id": "trace-123.abc"}
    assert get_correlation_id() == ""

    http_records = [r for r in capture_app_logs if r.getMessage().startswith("HTTP ")]
    assert len(http_records) == 1
    rec = http_records[0]
    assert rec.correlation_id == "trace-123.abc"
    assert "method=GET path=/api/echo status=200" in rec.getMessage()
    assert "SUPER_SECRET_QUERY_TOKEN" not in rec.getMessage()
    assert "SUPER_SECRET_BEARER_TOKEN" not in rec.getMessage()
    assert "person@example.com" not in rec.getMessage()


def test_request_context_middleware_replaces_unsafe_id_and_logs_errors(capture_app_logs):
    client = TestClient(_build_test_app(), raise_server_exceptions=False)
    resp = client.get("/api/echo", headers={"X-Request-ID": "bad id; drop table"})
    assert resp.status_code == 200
    returned_id = resp.headers["X-Request-ID"]
    assert uuid.UUID(returned_id).version == 4
    assert resp.json()["ctx_id"] == returned_id

    err_resp = client.get("/api/boom", headers={"X-Request-ID": "err-req-1"})
    assert err_resp.status_code == 500
    err_logs = [r for r in capture_app_logs if "path=/api/boom" in r.getMessage()]
    assert len(err_logs) == 1
    assert err_logs[0].levelno == logging.ERROR
    assert "error_type=RuntimeError" in err_logs[0].getMessage()
    assert "secret-token-value-123" not in err_logs[0].getMessage()
    assert get_correlation_id() == ""


def test_request_context_middleware_logs_healthy_probe_at_debug(capture_app_logs):
    client = TestClient(_build_test_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    assert uuid.UUID(resp.headers["X-Request-ID"]).version == 4

    health_logs = [r for r in capture_app_logs if "path=/health" in r.getMessage()]
    assert len(health_logs) == 1
    assert health_logs[0].levelno == logging.DEBUG


# ---------------------------------------------------------------------------
# Optional Sentry error monitoring tests
# ---------------------------------------------------------------------------


def test_monitoring_noop_when_dsn_unset_or_sdk_absent(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(monitoring.settings, "SENTRY_DSN", "", raising=False)
    assert monitoring.init_monitoring() is False
    assert monitoring.is_monitoring_enabled() is False
    assert monitoring.capture_exception(RuntimeError("x")) is None
    assert monitoring.capture_message("hello") is None

    # Simulate DSN present but sentry_sdk missing
    real_import = monitoring.importlib.import_module

    def _fake_import(name, *args, **kwargs):
        if name == "sentry_sdk":
            raise ImportError("No module named 'sentry_sdk'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(monitoring.importlib, "import_module", _fake_import)
    assert monitoring.init_monitoring(dsn="https://public@example.ingest.sentry.io/1") is False
    assert monitoring.is_monitoring_enabled() is False


def test_monitoring_initializes_with_pii_disabled_and_scrubber(monkeypatch):
    captured = {"init_kwargs": None, "tags": {}, "extras": {}, "events": []}

    class _FakeScope:
        def set_tag(self, k, v):
            captured["tags"][k] = v

        def set_extra(self, k, v):
            captured["extras"][k] = v

    @contextmanager
    def _fake_new_scope():
        yield _FakeScope()

    fake_sdk = types.SimpleNamespace(
        init=lambda **kwargs: captured.__setitem__("init_kwargs", kwargs),
        new_scope=_fake_new_scope,
        capture_exception=lambda exc: captured["events"].append(("exc", exc)) or "evt-1",
        capture_message=lambda msg, level="error": captured["events"].append(("msg", msg, level)) or "evt-2",
    )
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake_sdk)

    ok = monitoring.init_monitoring(
        dsn="https://public@example.ingest.sentry.io/1",
        environment="staging",
        traces_sample_rate=1.5,  # should clamp to 1.0
    )
    assert ok is True
    assert monitoring.is_monitoring_enabled() is True
    init_kwargs = captured["init_kwargs"]
    assert init_kwargs["send_default_pii"] is False
    assert init_kwargs["include_local_variables"] is False
    assert init_kwargs["before_send"] is monitoring.scrub_sentry_event
    assert init_kwargs["environment"] == "staging"
    assert init_kwargs["traces_sample_rate"] == 1.0

    token = set_correlation_id("mon-req-7")
    try:
        assert monitoring.capture_exception(RuntimeError("boom"), password="secret", safe_key="ok") == "evt-1"
        assert monitoring.capture_message("failed for alice@example.com with Bearer tok123") == "evt-2"
    finally:
        reset_correlation_id(token)

    assert captured["tags"]["correlation_id"] == "mon-req-7"
    assert captured["extras"]["password"] == "[REDACTED]"
    assert captured["extras"]["safe_key"] == "ok"
    _, msg, _ = captured["events"][1]
    assert "alice@example.com" not in msg
    assert "a***@example.com" in msg
    assert "tok123" not in msg


def test_scrub_sentry_event_removes_credentials_pii_and_bodies():
    raw_event = {
        "message": "DB postgresql://admin:topsecret@db.internal:5432/app failed for user.name@corp.com",
        "request": {
            "method": "POST",
            "url": "https://api.example.com/api/recruiter/screen",
            "query_string": "token=abc123&page=2&email=bob@example.com",
            "data": {"resume_text": "Confidential resume text"},
            "cookies": {"session": "xyz"},
            "headers": {
                "Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123",
                "Cookie": "sid=secret",
                "X-Request-ID": "req-99",
            },
        },
        "user": {
            "id": "42",
            "email": "private@example.com",
            "ip_address": "10.0.0.1",
            "username": "private_user",
        },
        "extra": {
            "resume_text": "Private CV",
            "database_url": "postgresql://u:p@host/db",
            "note": "JWT eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiI0MiJ9.sigpart",
            "safe_count": 3,
        },
    }

    scrubbed = monitoring.scrub_sentry_event(raw_event)
    assert scrubbed is not None
    serialized = json.dumps(scrubbed)

    for forbidden in (
        "topsecret",
        "user.name@corp.com",
        "abc123",
        "Confidential resume text",
        "xyz",
        "signature123",
        "sid=secret",
        "private@example.com",
        "10.0.0.1",
        "private_user",
        "Private CV",
        "postgresql://u:p@host/db",
        "sigpart",
    ):
        assert forbidden not in serialized

    assert scrubbed["request"]["headers"]["X-Request-ID"] == "req-99"
    assert scrubbed["request"]["headers"]["Authorization"] == "[REDACTED]"
    assert "data" not in scrubbed["request"]
    assert "cookies" not in scrubbed["request"]
    assert scrubbed["user"] == {"id": "42"}
    assert scrubbed["extra"]["safe_count"] == 3
    assert "***@" in scrubbed["message"]
    assert "u***@corp.com" in scrubbed["message"]
