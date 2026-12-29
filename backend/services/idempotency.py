"""Duplicate-submission protection (idempotency) helper for Nipun.

Guarantees:
- Scoped strictly by user_id + endpoint + SHA-256 request/content hash
  (or validated client-supplied Idempotency-Key header).
- Atomic claim prevents concurrent race duplicates (Redis SET NX EX when
  REDIS_URL is configured; thread-safe in-memory lock fallback otherwise).
- Short bounded TTL protects against double-clicks and network retries while
  preserving legitimate later resume versions, distinct labels, and distinct JDs.
- Failed requests release their in-flight lease so retries are never blocked.
- Graceful fail-open on Redis outage (never blocks legitimate submissions).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from backend.config import settings
from backend.logging_config import redact_url_credentials, sanitize_log_value

logger = logging.getLogger("resume_screener")

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_SAFE_ENDPOINT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _get_int_setting(name: str, default: int, *, minimum: int = 1, maximum: int = 3600) -> int:
    raw = getattr(settings, name, None)
    if raw is None:
        raw = os.getenv(name)
    try:
        value = int(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def _get_bool_setting(name: str, default: bool) -> bool:
    if hasattr(settings, name):
        val = getattr(settings, name)
        if isinstance(val, bool):
            return val
        return str(val).strip().lower() in ("true", "1", "yes", "on")
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("true", "1", "yes", "on")


def _get_str_setting(name: str, default: str = "") -> str:
    val = getattr(settings, name, None)
    if val is None:
        val = os.getenv(name, default)
    return str(val).strip()


def validate_idempotency_key(raw_key: Optional[str]) -> Optional[str]:
    """Validate an optional client-provided Idempotency-Key header value."""
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not cleaned:
        return None
    if not _IDEMPOTENCY_KEY_RE.match(cleaned):
        raise ValueError(
            "Invalid Idempotency-Key header: must be 8-128 characters using letters, digits, '.', '_', ':', or '-'."
        )
    return cleaned


def compute_submission_hash(
    *,
    endpoint: str,
    job_description: str = "",
    files: Sequence[Tuple[str, bytes]] = (),
    extra: Optional[Mapping[str, Any]] = None,
) -> str:
    """Compute a deterministic SHA-256 digest of a submission's logical identity."""
    file_entries = []
    for filename, content in files:
        content_bytes = content if isinstance(content, (bytes, bytearray)) else bytes(content or b"")
        file_entries.append(
            {
                "filename": (filename or "").strip(),
                "size": len(content_bytes),
                "sha256": hashlib.sha256(content_bytes).hexdigest(),
            }
        )

    payload = {
        "endpoint": (endpoint or "").strip().lower(),
        "job_description": (job_description or "").strip(),
        "files": file_entries,
        "extra": dict(extra or {}),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_idempotency_scope_key(
    *,
    user_id: int,
    endpoint: str,
    content_hash: str,
    client_key: Optional[str] = None,
) -> str:
    """Build a strict user+endpoint-scoped idempotency key."""
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("Idempotency scope requires a positive integer user_id")
    safe_endpoint = _SAFE_ENDPOINT_RE.sub("_", (endpoint or "submit").strip().lower()).strip("_") or "submit"
    prefix = _get_str_setting("IDEMPOTENCY_KEY_PREFIX", "nipun:idem:v1") or "nipun:idem:v1"
    if client_key:
        key_digest = hashlib.sha256(client_key.encode("utf-8")).hexdigest()
        return f"{prefix}:u{user_id}:{safe_endpoint}:k:{key_digest}"
    return f"{prefix}:u{user_id}:{safe_endpoint}:h:{content_hash}"


@dataclass
class IdempotencyClaim:
    """Result of attempting to claim an idempotency scope key."""

    key: str
    acquired: bool
    in_progress: bool = False
    is_replay: bool = False
    response_payload: Optional[Any] = None
    status_code: int = 200


class IdempotencyService:
    """Redis-optional duplicate-submission guard with bounded TTL and cleanup."""

    def __init__(self, max_entries: int = 2048):
        self._lock = threading.Lock()
        self._max_entries = max(32, int(max_entries))
        # key -> (expires_at_monotonic, state_json)
        self._memory: Dict[str, Tuple[float, str]] = {}
        self._redis_client: Any = None
        self._redis_url_loaded: Optional[str] = None
        self._redis_retry_after: float = 0.0

    def is_enabled(self) -> bool:
        return _get_bool_setting("IDEMPOTENCY_ENABLED", True)

    def _default_in_flight_ttl(self) -> int:
        return _get_int_setting("IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS", 120, minimum=5, maximum=600)

    def _default_result_ttl(self) -> int:
        return _get_int_setting("IDEMPOTENCY_TTL_SECONDS", 60, minimum=1, maximum=3600)

    def _get_redis_url(self) -> str:
        return _get_str_setting("REDIS_URL", "")

    def _get_redis_client(self) -> Any:
        redis_url = self._get_redis_url()
        if not redis_url:
            return None
        now = time.monotonic()
        with self._lock:
            if now < self._redis_retry_after:
                return None
            if self._redis_client is not None and self._redis_url_loaded == redis_url:
                return self._redis_client
        try:
            import redis

            client = redis.Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            with self._lock:
                self._redis_client = client
                self._redis_url_loaded = redis_url
                self._redis_retry_after = 0.0
            return client
        except Exception as exc:
            self._record_redis_failure("init", redis_url, exc)
            return None

    def _record_redis_failure(self, op: str, redis_url: str, exc: Exception) -> None:
        with self._lock:
            self._redis_retry_after = time.monotonic() + 5.0
        logger.warning(
            "Idempotency Redis %s failed for '%s' (%s: %s); failing open.",
            sanitize_log_value(op, max_len=20),
            redact_url_credentials(redis_url),
            type(exc).__name__,
            redact_url_credentials(sanitize_log_value(str(exc), max_len=160)),
        )

    def _cleanup_expired_locked(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._memory.items() if exp <= now]
        for k in expired:
            self._memory.pop(k, None)
        if len(self._memory) > self._max_entries:
            # Drop oldest expiring entries first
            ordered = sorted(self._memory.items(), key=lambda item: item[1][0])
            for k, _ in ordered[: len(self._memory) - self._max_entries]:
                self._memory.pop(k, None)

    def _parse_state(self, raw: str, key: str) -> IdempotencyClaim:
        try:
            state = json.loads(raw)
        except Exception:
            return IdempotencyClaim(key=key, acquired=False, in_progress=True)
        if state.get("state") == "completed":
            return IdempotencyClaim(
                key=key,
                acquired=False,
                is_replay=True,
                response_payload=state.get("response"),
                status_code=int(state.get("status_code", 200)),
            )
        return IdempotencyClaim(key=key, acquired=False, in_progress=True)

    def acquire(self, key: str, *, in_flight_ttl_seconds: Optional[int] = None) -> IdempotencyClaim:
        """Atomically claim a submission key, returning in-progress or replay if duplicate."""
        if not self.is_enabled():
            return IdempotencyClaim(key=key, acquired=True)

        ttl = (
            max(5, min(int(in_flight_ttl_seconds), 600))
            if in_flight_ttl_seconds is not None
            else self._default_in_flight_ttl()
        )
        pending_payload = json.dumps({"state": "in_progress", "ts": time.time()}, separators=(",", ":"))

        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                return IdempotencyClaim(key=key, acquired=True)
            try:
                was_set = client.set(key, pending_payload, nx=True, ex=ttl)
                if was_set:
                    return IdempotencyClaim(key=key, acquired=True)
                existing = client.get(key)
                if existing is None:
                    # Race expired between SET NX and GET; retry claim once
                    if client.set(key, pending_payload, nx=True, ex=ttl):
                        return IdempotencyClaim(key=key, acquired=True)
                    return IdempotencyClaim(key=key, acquired=False, in_progress=True)
                return self._parse_state(existing, key)
            except Exception as exc:
                self._record_redis_failure("acquire", redis_url, exc)
                return IdempotencyClaim(key=key, acquired=True)

        now = time.monotonic()
        with self._lock:
            self._cleanup_expired_locked(now)
            existing_entry = self._memory.get(key)
            if existing_entry is not None and existing_entry[0] > now:
                return self._parse_state(existing_entry[1], key)
            self._memory[key] = (now + ttl, pending_payload)
            return IdempotencyClaim(key=key, acquired=True)

    def complete(
        self,
        key: str,
        response_payload: Any,
        *,
        status_code: int = 200,
        ttl_seconds: Optional[int] = None,
    ) -> bool:
        """Record a completed JSON-safe response for short-window replay."""
        if not self.is_enabled():
            return False
        ttl = (
            max(1, min(int(ttl_seconds), 3600))
            if ttl_seconds is not None
            else self._default_result_ttl()
        )
        try:
            encoded = json.dumps(
                {
                    "state": "completed",
                    "status_code": int(status_code),
                    "response": response_payload,
                },
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            )
            max_bytes = _get_int_setting("IDEMPOTENCY_MAX_RESPONSE_BYTES", 262144, minimum=1024, maximum=2097152)
            if len(encoded.encode("utf-8")) > max_bytes:
                # Store completion marker without oversized body so duplicate is still blocked cleanly
                encoded = json.dumps(
                    {"state": "completed", "status_code": int(status_code), "response": None},
                    separators=(",", ":"),
                )
        except Exception as exc:
            logger.warning("Idempotency complete skipped (%s); releasing lock.", type(exc).__name__)
            self.release(key)
            return False

        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                return False
            try:
                client.set(key, encoded, ex=ttl)
                return True
            except Exception as exc:
                self._record_redis_failure("complete", redis_url, exc)
                return False

        now = time.monotonic()
        with self._lock:
            self._cleanup_expired_locked(now)
            self._memory[key] = (now + ttl, encoded)
        return True

    def release(self, key: str) -> None:
        """Release an in-flight lease after failure so retries can proceed immediately."""
        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                return
            try:
                client.delete(key)
            except Exception as exc:
                self._record_redis_failure("release", redis_url, exc)
            return

        with self._lock:
            self._memory.pop(key, None)

    def reset_for_tests(self) -> None:
        with self._lock:
            self._memory.clear()
            self._redis_client = None
            self._redis_url_loaded = None
            self._redis_retry_after = 0.0

    def set_redis_client_for_tests(self, client: Any, url: str = "redis://test:6379/0") -> None:
        with self._lock:
            self._redis_client = client
            self._redis_url_loaded = url
            self._redis_retry_after = 0.0


idempotency_service = IdempotencyService()
