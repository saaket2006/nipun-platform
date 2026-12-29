import logging
from typing import Optional

from slowapi import Limiter
from slowapi.util import get_remote_address

from backend.config import settings
from backend.logging_config import redact_url_credentials, sanitize_log_value

logger = logging.getLogger("resume_screener")


def create_limiter(storage_uri: Optional[str] = None) -> Limiter:
    """Create a SlowAPI Limiter using the configured storage URI.

    In development (DEBUG=True), initialization failures fall back to memory:// with a redacted warning.
    In production (DEBUG=False), an explicitly configured non-memory storage URI fails closed
    rather than silently downgrading to process-local memory://.
    """
    target_uri = (storage_uri if storage_uri is not None else settings.RATE_LIMIT_STORAGE_URI).strip() or "memory://"
    try:
        return Limiter(key_func=get_remote_address, storage_uri=target_uri)
    except Exception as exc:
        safe_uri = redact_url_credentials(target_uri)
        safe_err = redact_url_credentials(sanitize_log_value(str(exc), max_len=200))
        if not settings.DEBUG and target_uri != "memory://":
            logger.critical(
                "Rate limiter shared storage initialization failed in production for '%s' (%s: %s). "
                "Refusing to silently fall back to process-local memory://.",
                safe_uri,
                type(exc).__name__,
                safe_err,
            )
            raise RuntimeError(
                f"Configured rate-limit shared storage failed to initialize ({type(exc).__name__})."
            ) from None

        logger.warning(
            "Rate limiter storage initialization failed for '%s' (%s: %s). Falling back to memory://.",
            safe_uri,
            type(exc).__name__,
            safe_err,
        )
        return Limiter(key_func=get_remote_address, storage_uri="memory://")


limiter = create_limiter()
