"""Configurable Redis-optional caching helper for Nipun.

Design guarantees:
- Strict JSON-only serialization (no pickle or arbitrary Python objects).
- Strict user/role-scoped cache keys with SHA-256 parameter digests.
- Bounded TTLs clamped to [1, CACHE_MAX_TTL_SECONDS] (no permanent entries).
- Explicit sensitive-key and payload-size guards (no raw resumes or PII cached).
- Graceful fail-open on Redis outages with a short cooldown circuit breaker.
  Never affects or weakens SlowAPI rate limiting in backend/limiter.py.
- Bounded thread-safe in-memory TTL cache fallback when REDIS_URL is unset.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Mapping, Optional, Tuple

from backend.config import settings
from backend.logging_config import redact_url_credentials, sanitize_log_value

logger = logging.getLogger("resume_screener")

_KEY_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_ALLOWED_PRIMITIVES = (str, int, float, bool, type(None))

_FORBIDDEN_CACHE_KEYS = frozenset(
    {
        "extracted_text",
        "raw_text",
        "resume_bytes",
        "content_bytes",
        "hashed_password",
        "password",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "firebase_uid",
        "reset_token",
        "token_hash",
    }
)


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


def _get_int_setting(name: str, default: int, *, minimum: int = 1, maximum: int = 86400) -> int:
    raw = getattr(settings, name, None)
    if raw is None:
        raw = os.getenv(name)
    try:
        value = int(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def _get_float_setting(name: str, default: float, *, minimum: float = 0.05, maximum: float = 30.0) -> float:
    raw = getattr(settings, name, None)
    if raw is None:
        raw = os.getenv(name)
    try:
        value = float(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def _get_str_setting(name: str, default: str = "") -> str:
    val = getattr(settings, name, None)
    if val is None:
        val = os.getenv(name, default)
    return str(val).strip()


def _sanitize_segment(value: str, fallback: str = "default") -> str:
    cleaned = _KEY_SEGMENT_RE.sub("_", (value or "").strip().lower()).strip("_")
    return cleaned[:64] if cleaned else fallback


def _validate_json_safe(value: Any, *, depth: int = 0) -> None:
    """Ensure only plain JSON-safe values without forbidden PII/resume keys are cached."""
    if depth > 20:
        raise ValueError("Cache payload nesting exceeds safe limit")
    if isinstance(value, _ALLOWED_PRIMITIVES):
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_safe(item, depth=depth + 1)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError("Cache payload dictionary keys must be strings")
            if k.lower() in _FORBIDDEN_CACHE_KEYS:
                raise ValueError(f"Refusing to cache forbidden sensitive field '{k}'")
            _validate_json_safe(v, depth=depth + 1)
        return
    raise TypeError(f"Unsupported non-JSON cache value type: {type(value).__name__}")


def serialize_cache_value(value: Any, *, max_bytes: Optional[int] = None) -> str:
    """Validate and safely serialize a cache value as compact JSON."""
    _validate_json_safe(value)
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    limit = max_bytes if max_bytes is not None else _get_int_setting(
        "CACHE_MAX_VALUE_BYTES", 65536, minimum=256, maximum=1048576
    )
    if len(encoded.encode("utf-8")) > limit:
        raise ValueError(f"Cache payload exceeds maximum size of {limit} bytes")
    return encoded


def deserialize_cache_value(raw: Optional[str]) -> Any:
    """Safely deserialize a JSON string from cache."""
    if raw is None:
        return None
    return json.loads(raw)


def build_cache_key(
    namespace: str,
    *,
    role: str,
    user_id: int,
    scope: str = "summary",
    params: Optional[Mapping[str, Any]] = None,
) -> str:
    """Construct a strict user/role-scoped cache key."""
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("Cache key requires a positive integer user_id")
    prefix = _get_str_setting("CACHE_KEY_PREFIX", "nipun:cache:v1") or "nipun:cache:v1"
    ns = _sanitize_segment(namespace, "ns")
    rl = _sanitize_segment(role, "user")
    sc = _sanitize_segment(scope, "summary")
    if params:
        canonical = json.dumps(dict(params), sort_keys=True, separators=(",", ":"), default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
        return f"{prefix}:{ns}:{rl}:u{user_id}:{sc}:{digest}"
    return f"{prefix}:{ns}:{rl}:u{user_id}:{sc}"


def _build_user_prefix(namespace: str, *, role: str, user_id: int) -> str:
    prefix = _get_str_setting("CACHE_KEY_PREFIX", "nipun:cache:v1") or "nipun:cache:v1"
    ns = _sanitize_segment(namespace, "ns")
    rl = _sanitize_segment(role, "user")
    return f"{prefix}:{ns}:{rl}:u{int(user_id)}:"


def _clamp_ttl(ttl_seconds: Optional[int]) -> int:
    default_ttl = _get_int_setting("CACHE_DEFAULT_TTL_SECONDS", 60, minimum=1, maximum=3600)
    max_ttl = _get_int_setting("CACHE_MAX_TTL_SECONDS", 300, minimum=1, maximum=3600)
    if ttl_seconds is None:
        return min(default_ttl, max_ttl)
    return max(1, min(int(ttl_seconds), max_ttl))


class _InMemoryTTLCache:
    """Bounded, thread-safe in-memory TTL cache for single-worker dev/fallback usage."""

    def __init__(self, max_entries: int = 1024):
        self._max_entries = max(16, int(max_entries))
        self._store: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
        self._lock = threading.Lock()
        self.evictions = 0

    def _evict_expired_locked(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._store.items() if exp <= now]
        for k in expired:
            self._store.pop(k, None)

    def get(self, key: str) -> Optional[str]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            exp, payload = entry
            if exp <= now:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return payload

    def set(self, key: str, payload: str, ttl_seconds: int) -> bool:
        now = time.monotonic()
        expires_at = now + ttl_seconds
        with self._lock:
            self._evict_expired_locked(now)
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, payload)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)
                self.evictions += 1
        return True

    def delete(self, key: str) -> int:
        with self._lock:
            return 1 if self._store.pop(key, None) is not None else 0

    def delete_prefix(self, prefix: str) -> int:
        with self._lock:
            to_delete = [k for k in self._store if k.startswith(prefix)]
            for k in to_delete:
                self._store.pop(k, None)
            return len(to_delete)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self.evictions = 0

    def size(self) -> int:
        with self._lock:
            self._evict_expired_locked(time.monotonic())
            return len(self._store)


class CacheService:
    """Unified Redis-optional cache service with safe fail-open semantics."""

    def __init__(self):
        self._lock = threading.Lock()
        self._memory = _InMemoryTTLCache(
            max_entries=_get_int_setting("CACHE_MAX_MEMORY_ENTRIES", 1024, minimum=16, maximum=50000)
        )
        self._redis_client: Any = None
        self._redis_url_loaded: Optional[str] = None
        self._redis_retry_after: float = 0.0
        self._stats: Dict[str, int] = {
            "hits": 0,
            "misses": 0,
            "sets": 0,
            "deletes": 0,
            "errors": 0,
        }

    def _inc(self, metric: str, delta: int = 1) -> None:
        with self._lock:
            self._stats[metric] = self._stats.get(metric, 0) + delta

    def is_enabled(self) -> bool:
        return _get_bool_setting("CACHE_ENABLED", True)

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

        timeout = _get_float_setting("CACHE_SOCKET_TIMEOUT_SECONDS", 1.0, minimum=0.05, maximum=10.0)
        try:
            import redis  # Guarded optional import

            client = redis.Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=timeout,
                socket_timeout=timeout,
                health_check_interval=30,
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
        cooldown = _get_float_setting("CACHE_OUTAGE_COOLDOWN_SECONDS", 5.0, minimum=0.0, maximum=60.0)
        with self._lock:
            self._redis_retry_after = time.monotonic() + cooldown
            self._stats["errors"] = self._stats.get("errors", 0) + 1
        logger.warning(
            "Cache Redis %s failed for '%s' (%s: %s); failing open.",
            sanitize_log_value(op, max_len=20),
            redact_url_credentials(redis_url),
            type(exc).__name__,
            redact_url_credentials(sanitize_log_value(str(exc), max_len=160)),
        )

    def should_cache_for_session(self, db: Any) -> bool:
        """Return whether caching is safe for the provided SQLAlchemy Session.

        When Redis is configured, caching is always active (fail-open on errors).
        When using in-process memory fallback, avoid poisoning across ephemeral
        sqlite:///:memory: test runs or mock sessions unless explicitly forced.
        """
        if not self.is_enabled():
            return False
        if self._get_redis_url():
            return True
        if _get_bool_setting("CACHE_FORCE_MEMORY", False):
            return True
        if db is None:
            return True
        try:
            from sqlalchemy.engine import Engine
            from sqlalchemy.orm import Session

            if not isinstance(db, Session) or not type(db).__module__.startswith("sqlalchemy."):
                return False
            bind = db.get_bind()
            if not isinstance(bind, Engine):
                return False
            if bind.dialect.name == "sqlite":
                db_name = bind.url.database or ""
                if db_name in ("", ":memory:"):
                    return False
            return True
        except Exception:
            return False

    def get(self, key: str) -> Any:
        if not self.is_enabled():
            self._inc("misses")
            return None

        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                self._inc("misses")
                return None
            try:
                raw = client.get(key)
                if raw is None:
                    self._inc("misses")
                    return None
                value = deserialize_cache_value(raw)
                self._inc("hits")
                return value
            except Exception as exc:
                self._record_redis_failure("get", redis_url, exc)
                self._inc("misses")
                return None

        raw = self._memory.get(key)
        if raw is None:
            self._inc("misses")
            return None
        try:
            value = deserialize_cache_value(raw)
            self._inc("hits")
            return value
        except Exception:
            self._memory.delete(key)
            self._inc("errors")
            self._inc("misses")
            return None

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> bool:
        if not self.is_enabled():
            return False
        ttl = _clamp_ttl(ttl_seconds)
        try:
            payload = serialize_cache_value(value)
        except (TypeError, ValueError) as exc:
            self._inc("errors")
            logger.warning("Cache set skipped for invalid payload: %s", sanitize_log_value(str(exc), max_len=160))
            return False

        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                return False
            try:
                client.set(key, payload, ex=ttl)
                self._inc("sets")
                return True
            except Exception as exc:
                self._record_redis_failure("set", redis_url, exc)
                return False

        ok = self._memory.set(key, payload, ttl)
        if ok:
            self._inc("sets")
        return ok

    def delete(self, key: str) -> int:
        if not self.is_enabled():
            return 0
        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                return 0
            try:
                deleted = int(client.delete(key) or 0)
                if deleted:
                    self._inc("deletes", deleted)
                return deleted
            except Exception as exc:
                self._record_redis_failure("delete", redis_url, exc)
                return 0

        deleted = self._memory.delete(key)
        if deleted:
            self._inc("deletes", deleted)
        return deleted

    def invalidate_prefix(self, prefix: str) -> int:
        if not self.is_enabled():
            return 0
        redis_url = self._get_redis_url()
        if redis_url:
            client = self._get_redis_client()
            if client is None:
                return 0
            try:
                pattern = f"{prefix}*"
                deleted = 0
                batch = []
                for key in client.scan_iter(match=pattern, count=100):
                    batch.append(key)
                    if len(batch) >= 100:
                        deleted += int(client.delete(*batch) or 0)
                        batch.clear()
                if batch:
                    deleted += int(client.delete(*batch) or 0)
                if deleted:
                    self._inc("deletes", deleted)
                return deleted
            except Exception as exc:
                self._record_redis_failure("scan_delete", redis_url, exc)
                return 0

        deleted = self._memory.delete_prefix(prefix)
        if deleted:
            self._inc("deletes", deleted)
        return deleted

    def invalidate_user_namespace(self, namespace: str, *, role: str, user_id: int) -> int:
        return self.invalidate_prefix(_build_user_prefix(namespace, role=role, user_id=user_id))

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            stats = dict(self._stats)
        backend = "redis" if self._get_redis_url() else "memory"
        if not self.is_enabled():
            backend = "disabled"
        stats.update(
            {
                "enabled": self.is_enabled(),
                "backend": backend,
                "memory_entries": self._memory.size(),
                "memory_evictions": self._memory.evictions,
            }
        )
        return stats

    def reset_stats(self) -> None:
        with self._lock:
            for k in self._stats:
                self._stats[k] = 0

    def reset_for_tests(self) -> None:
        self._memory.clear()
        with self._lock:
            self._redis_client = None
            self._redis_url_loaded = None
            self._redis_retry_after = 0.0
            for k in self._stats:
                self._stats[k] = 0

    def set_redis_client_for_tests(self, client: Any, url: str = "redis://test:6379/0") -> None:
        with self._lock:
            self._redis_client = client
            self._redis_url_loaded = url
            self._redis_retry_after = 0.0


cache_service = CacheService()


def invalidate_candidate_dashboard(user_id: int) -> int:
    """Invalidate cached dashboard summaries for a candidate."""
    if not isinstance(user_id, int) or user_id <= 0:
        return 0
    return (
        cache_service.invalidate_user_namespace("candidate_stats", role="candidate", user_id=user_id)
        + cache_service.invalidate_user_namespace("candidate_resumes", role="candidate", user_id=user_id)
    )


def invalidate_recruiter_dashboard(user_id: int) -> int:
    """Invalidate cached dashboard summaries and job lists for a recruiter."""
    if not isinstance(user_id, int) or user_id <= 0:
        return 0
    return (
        cache_service.invalidate_user_namespace("recruiter_stats", role="recruiter", user_id=user_id)
        + cache_service.invalidate_user_namespace("recruiter_jobs", role="recruiter", user_id=user_id)
    )


def get_cache_stats() -> Dict[str, Any]:
    return cache_service.get_stats()


def get_stats_ttl_seconds() -> int:
    return _clamp_ttl(_get_int_setting("CACHE_STATS_TTL_SECONDS", 60, minimum=1, maximum=300))


def ping_redis_optional(timeout_seconds: float = 1.0) -> Optional[bool]:
    """Optional Redis connectivity probe for readiness checks (None if unconfigured)."""
    redis_url = _get_str_setting("REDIS_URL", "")
    if not redis_url:
        return None
    try:
        import redis

        client = redis.Redis.from_url(
            redis_url,
            socket_connect_timeout=timeout_seconds,
            socket_timeout=timeout_seconds,
        )
        return bool(client.ping())
    except Exception:
        return False
