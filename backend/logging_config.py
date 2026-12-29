import datetime
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar, Token
from logging.handlers import RotatingFileHandler
from typing import Any, Iterator, Optional

_ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_URL_CREDENTIALS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^@/\s]+)@")

REQUEST_ID_HEADER = "X-Request-ID"

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="")

_SAFE_EXTRA_FIELDS = (
    "event",
    "user_id",
    "method",
    "path",
    "status_code",
    "duration_ms",
    "operation",
    "task_name",
    "task_id",
    "task_status",
    "error_type",
    "component",
    "check_status",
    "client_ip",
    "attempt",
    "max_retries",
    "queue_backend",
)

_VALID_LOG_FORMATS = {"text", "json"}


def get_correlation_id() -> str:
    """Return the active request/task correlation ID, or empty string if unset."""
    return correlation_id_var.get()


def set_correlation_id(correlation_id: str) -> Token[str]:
    """Store a sanitized correlation ID in the current execution context."""
    safe_id = sanitize_log_value(correlation_id, max_len=64)
    return correlation_id_var.set(safe_id)


def reset_correlation_id(token: Token[str]) -> None:
    """Restore the previous correlation ID token in the current execution context."""
    correlation_id_var.reset(token)


def sanitize_log_value(value: Any, max_len: int = 200) -> str:
    """Strip ANSI escapes, newlines, and control characters from a log value and truncate."""
    if value is None:
        return ""
    text = _ANSI_ESCAPE_RE.sub("", str(value))
    text = _CONTROL_CHARS_RE.sub("", text)
    if max_len >= 0 and len(text) > max_len:
        return text[:max_len]
    return text


def mask_email(email: Optional[str]) -> str:
    """Mask an email address for safe logging (e.g., u***@example.com) and sanitize it."""
    if not email or not isinstance(email, str):
        return "<unknown>"
    cleaned = sanitize_log_value(email, max_len=320).strip()
    if not cleaned:
        return "<unknown>"
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.rsplit("@", 1)
    if not local or not domain:
        return "***"
    return sanitize_log_value(f"{local[0]}***@{domain}", max_len=320)


def redact_url_credentials(uri: Optional[str]) -> str:
    """Redact userinfo/passwords from connection URIs before logging."""
    if not uri:
        return ""
    return _URL_CREDENTIALS_RE.sub(r"\1***@", sanitize_log_value(uri, max_len=500))


def _redact_log_message(message: Any, max_len: int = 4000) -> str:
    """Sanitize a log message and redact URL credentials while preserving readable length."""
    if message is None:
        return ""
    text = _ANSI_ESCAPE_RE.sub("", str(message))
    text = _CONTROL_CHARS_RE.sub(" ", text).strip()
    text = _URL_CREDENTIALS_RE.sub(r"\1***@", text)
    if max_len >= 0 and len(text) > max_len:
        return text[:max_len]
    return text


class CorrelationIdFilter(logging.Filter):
    """Attach the active ContextVar correlation ID to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        cid = get_correlation_id()
        record.correlation_id = cid if cid else "-"
        return True


class JsonLogFormatter(logging.Formatter):
    """Single-line JSON formatter with correlation IDs and safe field sanitization."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.datetime.fromtimestamp(
            record.created, tz=datetime.timezone.utc
        ).isoformat().replace("+00:00", "Z")

        raw_cid = getattr(record, "correlation_id", None) or get_correlation_id()
        correlation_id = raw_cid if raw_cid and raw_cid != "-" else None

        payload: dict[str, Any] = {
            "timestamp": timestamp,
            "level": record.levelname,
            "logger": record.name,
            "message": _redact_log_message(record.getMessage()),
            "correlation_id": correlation_id,
            "module": record.module,
            "line": record.lineno,
        }

        for key in _SAFE_EXTRA_FIELDS:
            if key not in record.__dict__:
                continue
            val = record.__dict__[key]
            if val is None:
                continue
            if isinstance(val, (bool, int, float)):
                payload[key] = val
            else:
                payload[key] = sanitize_log_value(val, max_len=200)

        if record.exc_info:
            formatted_exc = self.formatException(record.exc_info)
            payload["exception"] = _redact_log_message(formatted_exc, max_len=4000)

        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


def resolve_log_format(log_format: Optional[str] = None) -> str:
    """Resolve the active log format ('text' or 'json'), defaulting safely to 'text'."""
    candidate = log_format if log_format is not None else os.getenv("LOG_FORMAT", "text")
    normalized = str(candidate or "text").strip().lower()
    if normalized in _VALID_LOG_FORMATS:
        return normalized
    return "text"


def elapsed_ms(start_time: float) -> float:
    """Compute elapsed wall time in milliseconds from a time.perf_counter() timestamp."""
    return round((time.perf_counter() - start_time) * 1000.0, 2)


def _sanitize_extra_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Return a sanitized subset of extra metadata fields safe for structured logging."""
    safe_extra: dict[str, Any] = {}
    for key, val in fields.items():
        if val is None or key not in _SAFE_EXTRA_FIELDS:
            continue
        if isinstance(val, (bool, int, float)):
            safe_extra[key] = val
        else:
            safe_extra[key] = sanitize_log_value(val, max_len=120)
    return safe_extra


def log_security_event(
    event: str,
    *,
    level: int = logging.WARNING,
    user_id: Optional[int] = None,
    email: Optional[str] = None,
    detail: Optional[str] = None,
    **fields: Any,
) -> None:
    """Emit a structured, sanitized security event log entry on the app logger."""
    app_logger = logging.getLogger("resume_screener")
    safe_event = sanitize_log_value(event, max_len=80)
    parts = [f"SECURITY_EVENT event={safe_event}"]
    extra: dict[str, Any] = {"event": safe_event}
    if user_id is not None:
        safe_user_id = sanitize_log_value(user_id, max_len=32)
        parts.append(f"user_id={safe_user_id}")
        extra["user_id"] = user_id if isinstance(user_id, int) else safe_user_id
    if email is not None:
        parts.append(f"email={mask_email(email)}")
    if detail is not None:
        parts.append(f"detail={sanitize_log_value(detail, max_len=200)}")
    for key, val in fields.items():
        if val is not None:
            safe_key = sanitize_log_value(key, max_len=40)
            safe_val = sanitize_log_value(val, max_len=120)
            parts.append(f"{safe_key}={safe_val}")
            if key in _SAFE_EXTRA_FIELDS:
                extra[key] = val if isinstance(val, (bool, int, float)) else safe_val
    app_logger.log(level, " | ".join(parts), extra=extra)


def log_task_event(
    task_name: str,
    status: str,
    *,
    task_id: Optional[Any] = None,
    duration_ms: Optional[float] = None,
    level: int = logging.INFO,
    error_type: Optional[str] = None,
    logger: Optional[logging.Logger] = None,
    **fields: Any,
) -> None:
    """Emit a sanitized task lifecycle log entry with structured extra metadata."""
    target_logger = logger or logging.getLogger("resume_screener")
    safe_task_name = sanitize_log_value(task_name, max_len=80)
    safe_status = sanitize_log_value(status, max_len=40)
    parts = [
        f"TASK_EVENT task={safe_task_name}",
        f"status={safe_status}",
    ]
    extra: dict[str, Any] = {
        "task_name": safe_task_name,
        "task_status": safe_status,
    }
    if task_id is not None:
        safe_task_id = sanitize_log_value(task_id, max_len=64)
        parts.append(f"task_id={safe_task_id}")
        extra["task_id"] = task_id if isinstance(task_id, int) else safe_task_id
    if duration_ms is not None:
        rounded = round(float(duration_ms), 2)
        parts.append(f"duration_ms={rounded:.2f}")
        extra["duration_ms"] = rounded
    if error_type is not None:
        safe_error_type = sanitize_log_value(error_type, max_len=80)
        parts.append(f"error_type={safe_error_type}")
        extra["error_type"] = safe_error_type
    for key, val in fields.items():
        if val is not None:
            safe_key = sanitize_log_value(key, max_len=40)
            safe_val = sanitize_log_value(val, max_len=120)
            parts.append(f"{safe_key}={safe_val}")
    extra.update(_sanitize_extra_fields(fields))
    target_logger.log(level, " | ".join(parts), extra=extra)


@contextmanager
def log_operation_duration(
    operation: str,
    *,
    logger: Optional[logging.Logger] = None,
    level: int = logging.INFO,
    **fields: Any,
) -> Iterator[None]:
    """Log completion or failure duration of an operation without leaking exception details."""
    target_logger = logger or logging.getLogger("resume_screener")
    safe_op = sanitize_log_value(operation, max_len=80)
    start = time.perf_counter()
    extra_base = _sanitize_extra_fields(fields)
    extra_base["operation"] = safe_op
    try:
        yield
    except Exception as exc:
        duration = elapsed_ms(start)
        err_type = type(exc).__name__
        extra = {**extra_base, "duration_ms": duration, "error_type": err_type}
        target_logger.log(
            logging.ERROR,
            "OPERATION operation=%s | status=failed | duration_ms=%.2f | error_type=%s",
            safe_op,
            duration,
            err_type,
            extra=extra,
        )
        raise
    else:
        duration = elapsed_ms(start)
        extra = {**extra_base, "duration_ms": duration}
        target_logger.log(
            level,
            "OPERATION operation=%s | status=completed | duration_ms=%.2f",
            safe_op,
            duration,
            extra=extra,
        )


def setup_logging(log_level: str = "INFO", log_format: Optional[str] = None):
    """Initialize application logging with correlation IDs and text or JSON formatting."""
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.join(backend_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "app.log")

    resolved_format = resolve_log_format(log_format)
    correlation_filter = CorrelationIdFilter()

    if resolved_format == "json":
        console_format: logging.Formatter = JsonLogFormatter()
        file_format: logging.Formatter = JsonLogFormatter()
    else:
        console_format = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | req=%(correlation_id)s | %(message)s",
            datefmt="%H:%M:%S",
        )
        file_format = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | req=%(correlation_id)s | "
            "%(name)s:%(filename)s:%(lineno)d | %(message)s"
        )

    logger = logging.getLogger("resume_screener")
    logger.setLevel(log_level)
    logger.handlers.clear()

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(console_format)
    console_handler.setLevel(log_level)
    console_handler.addFilter(correlation_filter)
    logger.addHandler(console_handler)

    try:
        file_handler = RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(file_format)
        file_handler.setLevel(log_level)
        file_handler.addFilter(correlation_filter)
        logger.addHandler(file_handler)
        logger.info(
            "Logging initialized (format=%s). Log file saved at: %s",
            resolved_format,
            log_file,
        )
    except Exception as e:
        logger.warning("Could not create file log handler: %s", type(e).__name__)

    logger.propagate = False
