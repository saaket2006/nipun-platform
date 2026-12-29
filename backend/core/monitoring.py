import importlib
import logging
import os
import re
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode

from backend.config import settings
from backend.logging_config import get_correlation_id, mask_email, sanitize_log_value

logger = logging.getLogger("resume_screener")

_REDACTED = "[REDACTED]"
_URL_CREDENTIALS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^@/\s]+)@")
_BEARER_TOKEN_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_SENSITIVE_KEY_EXACT = frozenset({
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "api_key",
    "apikey",
    "token",
    "id_token",
    "access_token",
    "refresh_token",
    "reset_token",
    "password",
    "passwd",
    "hashed_password",
    "secret",
    "jwt_secret",
    "dsn",
    "sentry_dsn",
    "database_url",
    "direct_database_url",
    "redis_url",
    "firebase_credentials_json",
    "firebase_service_account_key",
    "email",
    "email_pass",
    "resume",
    "resume_text",
    "extracted_text",
    "job_description",
    "raw_body",
    "body",
    "phone",
    "address",
    "ip_address",
    "username",
})

_SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "credential",
    "private_key",
    "resume_text",
    "extracted_text",
    "database_url",
    "redis_url",
    "dsn",
)

_SENSITIVE_USER_FIELDS = frozenset({"email", "ip_address", "username", "geo"})
_MAX_SCRUB_DEPTH = 8

_sentry_sdk: Any = None
_monitoring_enabled: bool = False


def _is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    lowered = key.strip().lower()
    if lowered in _SENSITIVE_KEY_EXACT:
        return True
    return any(substr in lowered for substr in _SENSITIVE_KEY_SUBSTRINGS)


def _scrub_string(value: str) -> str:
    text = _URL_CREDENTIALS_RE.sub(r"\1***@", value)
    text = _BEARER_TOKEN_RE.sub("Bearer [REDACTED]", text)
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    text = _EMAIL_RE.sub(lambda m: mask_email(m.group(0)), text)
    return text


def _scrub_query_string(query_string: Any) -> Any:
    if isinstance(query_string, dict):
        return {
            k: (_REDACTED if _is_sensitive_key(k) else _scrub_value(v, k, 1))
            for k, v in query_string.items()
        }
    if not isinstance(query_string, str) or not query_string:
        return query_string
    try:
        pairs = parse_qsl(query_string, keep_blank_values=True)
        if not pairs:
            return _scrub_string(query_string)
        scrubbed_pairs = [
            (k, _REDACTED if _is_sensitive_key(k) else _scrub_string(v))
            for k, v in pairs
        ]
        return urlencode(scrubbed_pairs)
    except Exception:
        return _REDACTED


def _scrub_value(value: Any, key: Optional[str] = None, _depth: int = 0) -> Any:
    if key is not None and _is_sensitive_key(key):
        return _REDACTED
    if _depth > _MAX_SCRUB_DEPTH:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        return {
            k: _scrub_value(v, key=str(k), _depth=_depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item, _depth=_depth + 1) for item in value)
    if isinstance(value, str):
        return _scrub_string(value)
    return value


def scrub_sentry_event(
    event: dict[str, Any],
    hint: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Scrub credentials, tokens, emails, request bodies, and resume text from Sentry events."""
    try:
        if not isinstance(event, dict):
            return None

        scrubbed: dict[str, Any] = {}
        for key, value in event.items():
            if key == "request" and isinstance(value, dict):
                req_clean: dict[str, Any] = {}
                for rk, rv in value.items():
                    rk_lower = str(rk).lower()
                    if rk_lower in ("data", "cookies", "body"):
                        continue
                    if rk_lower == "headers" and isinstance(rv, dict):
                        req_clean[rk] = {
                            hk: (_REDACTED if _is_sensitive_key(str(hk)) else _scrub_value(hv, str(hk), 1))
                            for hk, hv in rv.items()
                        }
                    elif rk_lower == "query_string":
                        req_clean[rk] = _scrub_query_string(rv)
                    else:
                        req_clean[rk] = _scrub_value(rv, rk, 1)
                scrubbed[key] = req_clean
            elif key == "user" and isinstance(value, dict):
                scrubbed[key] = {
                    uk: _scrub_value(uv, str(uk), 1)
                    for uk, uv in value.items()
                    if str(uk).lower() not in _SENSITIVE_USER_FIELDS and not _is_sensitive_key(str(uk))
                }
            else:
                scrubbed[key] = _scrub_value(value, key, 0)

        return scrubbed
    except Exception as exc:
        logger.warning(
            "Dropping monitoring event because scrubber failed (%s).",
            type(exc).__name__,
        )
        return None


def _parse_sample_rate(raw_value: Any) -> float:
    if raw_value is None or raw_value == "":
        return 0.0
    try:
        rate = float(raw_value)
    except (TypeError, ValueError):
        return 0.0
    if rate < 0.0:
        return 0.0
    if rate > 1.0:
        return 1.0
    return rate


def init_monitoring(
    *,
    dsn: Optional[str] = None,
    environment: Optional[str] = None,
    traces_sample_rate: Optional[float] = None,
    release: Optional[str] = None,
) -> bool:
    """
    Initialize optional Sentry error monitoring if configured and installed.

    Returns True when monitoring is active, or False when cleanly disabled as a no-op.
    """
    global _sentry_sdk, _monitoring_enabled

    resolved_dsn = (
        dsn
        if dsn is not None
        else (getattr(settings, "SENTRY_DSN", "") or os.getenv("SENTRY_DSN", ""))
    ).strip()

    if not resolved_dsn:
        _sentry_sdk = None
        _monitoring_enabled = False
        return False

    try:
        sdk = importlib.import_module("sentry_sdk")
    except ImportError:
        logger.warning(
            "Error monitoring disabled: SENTRY_DSN is set but optional package 'sentry-sdk' is not installed."
        )
        _sentry_sdk = None
        _monitoring_enabled = False
        return False

    raw_env = (
        environment
        if environment is not None
        else (getattr(settings, "SENTRY_ENVIRONMENT", "") or os.getenv("SENTRY_ENVIRONMENT", ""))
    )
    resolved_env = (
        sanitize_log_value(raw_env, max_len=40)
        if str(raw_env).strip()
        else ("development" if getattr(settings, "DEBUG", False) else "production")
    )

    raw_rate = (
        traces_sample_rate
        if traces_sample_rate is not None
        else getattr(settings, "SENTRY_TRACES_SAMPLE_RATE", os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.0"))
    )
    resolved_rate = _parse_sample_rate(raw_rate)

    init_kwargs: dict[str, Any] = {
        "dsn": resolved_dsn,
        "environment": resolved_env,
        "traces_sample_rate": resolved_rate,
        "send_default_pii": False,
        "include_local_variables": False,
        "before_send": scrub_sentry_event,
    }
    if release:
        init_kwargs["release"] = sanitize_log_value(release, max_len=100)

    try:
        sdk.init(**init_kwargs)
    except Exception as exc:
        logger.error(
            "Error monitoring initialization failed (%s). Continuing without monitoring.",
            type(exc).__name__,
        )
        _sentry_sdk = None
        _monitoring_enabled = False
        return False

    _sentry_sdk = sdk
    _monitoring_enabled = True
    logger.info(
        "Error monitoring initialized (environment=%s, traces_sample_rate=%.2f, send_default_pii=False).",
        resolved_env,
        resolved_rate,
    )
    return True


def is_monitoring_enabled() -> bool:
    """Return True if optional error monitoring is currently initialized and active."""
    return _monitoring_enabled and _sentry_sdk is not None


def reset_monitoring_state() -> None:
    """Reset module-level monitoring state (primarily for unit tests)."""
    global _sentry_sdk, _monitoring_enabled
    _sentry_sdk = None
    _monitoring_enabled = False


def capture_exception(exc: BaseException, **context: Any) -> Optional[str]:
    """Capture an exception via Sentry if enabled, otherwise safely no-op."""
    if not is_monitoring_enabled():
        return None
    try:
        correlation_id = get_correlation_id()
        safe_context = _scrub_value(context) if context else {}
        scope_ctx = getattr(_sentry_sdk, "new_scope", None) or getattr(_sentry_sdk, "push_scope", None)
        if callable(scope_ctx):
            with scope_ctx() as scope:
                if correlation_id:
                    scope.set_tag("correlation_id", correlation_id)
                for key, val in safe_context.items():
                    scope.set_extra(str(key), val)
                return _sentry_sdk.capture_exception(exc)
        return _sentry_sdk.capture_exception(exc)
    except Exception as err:
        logger.warning("Monitoring capture_exception failed (%s).", type(err).__name__)
        return None


def capture_message(message: str, level: str = "error", **context: Any) -> Optional[str]:
    """Capture a scrubbed diagnostic message via Sentry if enabled, otherwise safely no-op."""
    if not is_monitoring_enabled():
        return None
    try:
        safe_message = _scrub_string(sanitize_log_value(message, max_len=500))
        correlation_id = get_correlation_id()
        safe_context = _scrub_value(context) if context else {}
        scope_ctx = getattr(_sentry_sdk, "new_scope", None) or getattr(_sentry_sdk, "push_scope", None)
        if callable(scope_ctx):
            with scope_ctx() as scope:
                if correlation_id:
                    scope.set_tag("correlation_id", correlation_id)
                for key, val in safe_context.items():
                    scope.set_extra(str(key), val)
                return _sentry_sdk.capture_message(safe_message, level=level)
        return _sentry_sdk.capture_message(safe_message, level=level)
    except Exception as err:
        logger.warning("Monitoring capture_message failed (%s).", type(err).__name__)
        return None
