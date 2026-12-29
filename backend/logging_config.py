import os
import re
import logging
from logging.handlers import RotatingFileHandler
from typing import Any, Optional

_ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_URL_CREDENTIALS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^@/\s]+)@")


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
    parts = [f"SECURITY_EVENT event={sanitize_log_value(event, max_len=80)}"]
    if user_id is not None:
        parts.append(f"user_id={sanitize_log_value(user_id, max_len=32)}")
    if email is not None:
        parts.append(f"email={mask_email(email)}")
    if detail is not None:
        parts.append(f"detail={sanitize_log_value(detail, max_len=200)}")
    for key, val in fields.items():
        if val is not None:
            safe_key = sanitize_log_value(key, max_len=40)
            safe_val = sanitize_log_value(val, max_len=120)
            parts.append(f"{safe_key}={safe_val}")
    app_logger.log(level, " | ".join(parts))


def setup_logging(log_level: str = "INFO"):
    # Ensure logs directory exists in the workspace
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.join(backend_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "app.log")

    # Define formats
    console_format = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%H:%M:%S")
    file_format = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s:%(filename)s:%(lineno)d | %(message)s")

    # Get the app-specific logger
    logger = logging.getLogger("resume_screener")
    logger.setLevel(log_level)
    logger.handlers.clear()  # Clear existing handlers to prevent double logs

    # Console Handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(console_format)
    console_handler.setLevel(log_level)
    logger.addHandler(console_handler)

    # File Handler (rotating logs, max 5MB, keeping 3 backups)
    try:
        file_handler = RotatingFileHandler(log_file, maxBytes=5*1024*1024, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(file_format)
        file_handler.setLevel(log_level)
        logger.addHandler(file_handler)
        logger.info(f"Logging initialized. Log file saved at: {log_file}")
    except Exception as e:
        logger.warning(f"Could not create file log handler: {e}")

    # Prevent logs from propagating to the default root logger
    logger.propagate = False
