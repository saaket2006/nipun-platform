import logging
import re
import time
import uuid
from typing import Optional

from backend.logging_config import (
    REQUEST_ID_HEADER,
    elapsed_ms,
    reset_correlation_id,
    sanitize_log_value,
    set_correlation_id,
)

logger = logging.getLogger("resume_screener")

MAX_REQUEST_ID_LENGTH = 64
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_REQUEST_ID_HEADER_LOWER = REQUEST_ID_HEADER.lower().encode("ascii")
_QUIET_HEALTH_PATHS = frozenset({"/health", "/ready"})


def resolve_request_id(raw_value: Optional[str]) -> str:
    """Validate an incoming X-Request-ID header or generate a safe UUID4."""
    if isinstance(raw_value, str) and 1 <= len(raw_value) <= MAX_REQUEST_ID_LENGTH:
        if _SAFE_REQUEST_ID_RE.fullmatch(raw_value):
            return raw_value
    return str(uuid.uuid4())


def _extract_request_id_header(headers: list[tuple[bytes, bytes]]) -> Optional[str]:
    """Extract the first X-Request-ID header value if valid ASCII."""
    for name, value in headers:
        if name.lower() == _REQUEST_ID_HEADER_LOWER:
            try:
                return value.decode("ascii")
            except UnicodeDecodeError:
                return None
    return None


class RequestContextMiddleware:
    """Pure ASGI middleware for correlation IDs, safe request logging, and X-Request-ID echoing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = scope.get("headers") or []
        raw_request_id = _extract_request_id_header(headers)
        request_id = resolve_request_id(raw_request_id)

        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        token = set_correlation_id(request_id)
        start_time = time.perf_counter()
        status_code = 500
        error_type: Optional[str] = None
        safe_method = sanitize_log_value(scope.get("method", "UNKNOWN"), max_len=16)
        safe_path = sanitize_log_value(scope.get("path", ""), max_len=200)

        async def send_with_request_id(message):
            nonlocal status_code
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 500))
                existing_headers = list(message.get("headers") or [])
                filtered_headers = [
                    (k, v) for (k, v) in existing_headers if k.lower() != _REQUEST_ID_HEADER_LOWER
                ]
                filtered_headers.append(
                    (_REQUEST_ID_HEADER_LOWER, request_id.encode("ascii"))
                )
                message = {**message, "headers": filtered_headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as exc:
            status_code = 500
            error_type = type(exc).__name__
            raise
        finally:
            duration = elapsed_ms(start_time)
            if error_type is not None or status_code >= 500:
                log_level = logging.ERROR
            elif safe_path in _QUIET_HEALTH_PATHS and status_code < 400:
                log_level = logging.DEBUG
            else:
                log_level = logging.INFO

            extra: dict[str, object] = {
                "method": safe_method,
                "path": safe_path,
                "status_code": status_code,
                "duration_ms": duration,
            }
            if error_type is not None:
                extra["error_type"] = error_type
                logger.log(
                    log_level,
                    "HTTP method=%s path=%s status=%d duration_ms=%.2f error_type=%s",
                    safe_method,
                    safe_path,
                    status_code,
                    duration,
                    error_type,
                    extra=extra,
                )
            else:
                logger.log(
                    log_level,
                    "HTTP method=%s path=%s status=%d duration_ms=%.2f",
                    safe_method,
                    safe_path,
                    status_code,
                    duration,
                    extra=extra,
                )
            reset_correlation_id(token)
