import asyncio
import importlib
import logging
import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.config import settings
from backend.database import database as database_module

logger = logging.getLogger("resume_screener")

router = APIRouter(tags=["Health"])

_DEFAULT_TIMEOUT_SECONDS = 2.0
_MIN_TIMEOUT_SECONDS = 0.1
_MAX_TIMEOUT_SECONDS = 30.0


def _get_ready_timeout() -> float:
    raw = getattr(settings, "READY_CHECK_TIMEOUT_SECONDS", None)
    if raw is None or raw == "":
        raw = os.getenv("READY_CHECK_TIMEOUT_SECONDS", str(_DEFAULT_TIMEOUT_SECONDS))
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT_SECONDS
    return max(_MIN_TIMEOUT_SECONDS, min(_MAX_TIMEOUT_SECONDS, timeout))


def _get_redis_url() -> str:
    raw = getattr(settings, "REDIS_URL", None)
    if raw is None:
        raw = os.getenv("REDIS_URL", "")
    return str(raw or "").strip()


def _ping_database_sync() -> None:
    with database_module.engine.connect() as conn:
        conn.execute(text("SELECT 1"))


def _ping_redis_sync(redis_url: str, timeout: float) -> bool:
    redis_mod = importlib.import_module("redis")
    client = redis_mod.from_url(
        redis_url,
        socket_connect_timeout=timeout,
        socket_timeout=timeout,
    )
    try:
        return bool(client.ping())
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass


async def _check_database(timeout: float) -> str:
    try:
        await asyncio.wait_for(asyncio.to_thread(_ping_database_sync), timeout=timeout)
        return "ok"
    except (asyncio.TimeoutError, TimeoutError):
        logger.error("Readiness check failed: component=database status=timeout timeout_s=%.2f", timeout)
        return "timeout"
    except Exception as exc:
        logger.error(
            "Readiness check failed: component=database status=unavailable error_type=%s",
            type(exc).__name__,
        )
        return "unavailable"


async def _check_redis(redis_url: str, timeout: float) -> str:
    if not redis_url:
        return "not_configured"
    try:
        ok = await asyncio.wait_for(
            asyncio.to_thread(_ping_redis_sync, redis_url, timeout),
            timeout=timeout,
        )
        if ok:
            return "ok"
        logger.error("Readiness check failed: component=redis status=unavailable")
        return "unavailable"
    except ImportError:
        logger.warning(
            "Readiness check failed: component=redis status=unavailable error_type=ImportError"
        )
        return "unavailable"
    except (asyncio.TimeoutError, TimeoutError):
        logger.error("Readiness check failed: component=redis status=timeout timeout_s=%.2f", timeout)
        return "timeout"
    except Exception as exc:
        logger.error(
            "Readiness check failed: component=redis status=unavailable error_type=%s",
            type(exc).__name__,
        )
        return "unavailable"


@router.api_route("/ready", methods=["GET", "HEAD"])
async def readiness_check():
    """Readiness probe verifying PostgreSQL (and optional Redis) connectivity with bounded timeouts."""
    timeout = _get_ready_timeout()
    redis_url = _get_redis_url()

    db_status, redis_status = await asyncio.gather(
        _check_database(timeout),
        _check_redis(redis_url, timeout),
    )

    is_ready = db_status == "ok" and redis_status in ("ok", "not_configured")
    payload = {
        "status": "ready" if is_ready else "not_ready",
        "checks": {
            "database": db_status,
            "redis": redis_status,
        },
    }
    return JSONResponse(
        status_code=200 if is_ready else 503,
        content=payload,
        headers={"Cache-Control": "no-store"},
    )
