"""Durable background screening task queue built on ScreeningTask.

Supports two execution modes seamlessly:
1. Redis-accelerated queue: when REDIS_URL is configured and reachable, task IDs
   are pushed to a Redis list after committing the durable DB row.
2. Direct DB-polled fallback: when REDIS_URL is absent or unreachable, workers
   safely poll PostgreSQL/SQLite for queued or stale-lease tasks.

Security & reliability guarantees:
- Durable DB row is always committed BEFORE enqueueing to Redis.
- Ownership is enforced on all status/list queries via recruiter_id.
- Atomic conditional UPDATE prevents duplicate claiming across concurrent workers.
- Bounded retries (max_attempts), execution timeouts, and stale-lock recovery.
- Transient extracted resume text in task_payload is cleared immediately upon
  completion or terminal failure to minimize stored PII.
- Logs never include raw resume text, candidate emails, or Redis credentials.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import and_, or_, update
from sqlalchemy.orm import Session

from backend.config import settings
from backend.logging_config import redact_url_credentials, sanitize_log_value
from backend.models.models import ScreeningTask
from backend.services.cache import invalidate_recruiter_dashboard

logger = logging.getLogger("resume_screener")

VALID_TASK_STATUSES = frozenset({"queued", "processing", "completed", "failed"})
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _get_str_setting(name: str, default: str = "") -> str:
    val = getattr(settings, name, None)
    if val is None:
        val = os.getenv(name, default)
    return str(val).strip()


def _get_int_setting(name: str, default: int, *, minimum: int = 1, maximum: int = 3600) -> int:
    raw = getattr(settings, name, None)
    if raw is None:
        raw = os.getenv(name)
    try:
        value = int(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def resolve_correlation_id(raw_request_id: Optional[str] = None) -> str:
    """Validate an incoming correlation ID or generate a fresh UUID4."""
    if raw_request_id:
        cleaned = raw_request_id.strip()
        if _REQUEST_ID_RE.match(cleaned):
            return cleaned
    return str(uuid.uuid4())


def get_queue_name() -> str:
    return _get_str_setting("REDIS_QUEUE_KEY", "nipun:queue:screening") or "nipun:queue:screening"


def _get_redis_client(override_client: Any = None) -> Any:
    if override_client is not None:
        return override_client
    redis_url = _get_str_setting("REDIS_URL", "")
    if not redis_url:
        return None
    try:
        import redis

        return redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=2.0,
        )
    except Exception as exc:
        logger.warning(
            "Task queue Redis init failed for '%s' (%s); falling back to DB polling.",
            redact_url_credentials(redis_url),
            type(exc).__name__,
        )
        return None


def _push_task_id_to_redis(task_id: int, redis_client: Any = None) -> bool:
    client = _get_redis_client(redis_client)
    if client is None:
        return False
    try:
        client.lpush(get_queue_name(), str(task_id))
        return True
    except Exception as exc:
        logger.warning(
            "Task queue Redis push failed for task_id=%d (%s); task remains durable in DB.",
            task_id,
            type(exc).__name__,
        )
        return False


def _pop_task_id_from_redis(redis_client: Any = None) -> Optional[int]:
    client = _get_redis_client(redis_client)
    if client is None:
        return None
    try:
        raw = client.rpop(get_queue_name())
        if raw is None:
            return None
        return int(raw)
    except Exception as exc:
        logger.warning("Task queue Redis pop failed (%s); falling back to DB poll.", type(exc).__name__)
        return None


def sanitize_ranked_results_for_recruiter(results: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Strip candidate-only recommendations, raw text, and pipeline objects from results."""
    clean_ranked_results: List[Dict[str, Any]] = []
    for cand in results:
        if not isinstance(cand, dict):
            continue
        meta = cand.get("analysis_metadata")
        if isinstance(meta, dict):
            meta = {k: v for k, v in meta.items() if k != "recommendations"}
        clean_cand = {
            "rank": cand.get("rank"),
            "name": cand.get("name"),
            "email": cand.get("email"),
            "phone": cand.get("phone"),
            "linkedin": cand.get("linkedin"),
            "github": cand.get("github"),
            "experience": cand.get("experience", 0),
            "education": cand.get("education", "None"),
            "projects": cand.get("projects", 0),
            "similarity_score": cand.get("similarity_score", 0),
            "skill_score": cand.get("skill_score", 0),
            "experience_score": cand.get("experience_score", 0),
            "education_score": cand.get("education_score", 0),
            "projects_score": cand.get("projects_score", 0),
            "matched_skills": cand.get("matched_skills", []),
            "missing_skills": cand.get("missing_skills", []),
            "extracted_skills": cand.get("extracted_skills", []),
            "semantic_score": cand.get("semantic_score", 0.0),
            "semantic_data": cand.get("semantic_data"),
            "xai_explanations": cand.get("xai_explanations"),
            "analysis_metadata": meta,
        }
        if cand.get("status"):
            clean_cand["status"] = cand["status"]
        if cand.get("error"):
            clean_cand["error"] = cand["error"]
        clean_ranked_results.append(clean_cand)
    return clean_ranked_results


def enqueue_screening_task(
    db: Session,
    *,
    recruiter_id: int,
    role: str,
    job_description: str,
    resumes_payload: Sequence[Dict[str, Any]],
    jd_id: Optional[int] = None,
    profile_id: Optional[int] = None,
    custom_scoring_config: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
    max_attempts: Optional[int] = None,
    redis_client: Any = None,
) -> ScreeningTask:
    """Persist a queued ScreeningTask durably and optionally signal Redis."""
    if not job_description or not job_description.strip():
        raise ValueError("Job description is required")
    if not resumes_payload:
        raise ValueError("At least one resume is required")

    safe_max_attempts = (
        max(1, min(int(max_attempts), 5))
        if max_attempts is not None
        else _get_int_setting("TASK_MAX_ATTEMPTS", 3, minimum=1, maximum=5)
    )
    corr_id = resolve_correlation_id(correlation_id)

    # Store only filename + extracted raw_text transiently; cleared on completion/terminal failure.
    durable_items = [
        {
            "filename": sanitize_log_value(item.get("filename", "resume"), max_len=255),
            "raw_text": str(item.get("raw_text", "")),
        }
        for item in resumes_payload
    ]

    now = datetime.datetime.utcnow()
    task = ScreeningTask(
        recruiter_id=recruiter_id,
        role=(role or "General Screening")[:255],
        job_description=job_description,
        resume_count=len(durable_items),
        ranked_results=[],
        status="queued",
        attempts=0,
        max_attempts=safe_max_attempts,
        error_message=None,
        correlation_id=corr_id,
        jd_id=jd_id,
        profile_id=profile_id,
        custom_scoring_config=custom_scoring_config,
        task_payload={"resumes": durable_items},
        created_at=now,
        updated_at=now,
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    pushed = _push_task_id_to_redis(task.id, redis_client=redis_client)
    logger.info(
        "TASK_EVENT event=enqueued task_id=%d recruiter_id=%d resumes=%d correlation_id=%s dispatch=%s",
        task.id,
        recruiter_id,
        len(durable_items),
        corr_id,
        "redis" if pushed else "db_poll",
    )
    return task


def recover_stale_tasks(db: Session, *, now: Optional[datetime.datetime] = None) -> int:
    """Re-queue or terminally fail processing tasks whose worker lease has expired."""
    current = now or datetime.datetime.utcnow()
    stale_tasks = (
        db.query(ScreeningTask)
        .filter(
            ScreeningTask.status == "processing",
            ScreeningTask.locked_until.isnot(None),
            ScreeningTask.locked_until < current,
        )
        .all()
    )
    recovered = 0
    for task in stale_tasks:
        if task.attempts >= task.max_attempts:
            task.status = "failed"
            task.error_message = "Task exceeded maximum retry attempts after worker lease expired."
            task.completed_at = current
            task.task_payload = None
        else:
            task.status = "queued"
            task.error_message = "Recovered after worker lease expired; re-queued."
        task.locked_until = None
        task.updated_at = current
        recovered += 1
        logger.warning(
            "TASK_EVENT event=recovered task_id=%d status=%s attempts=%d/%d correlation_id=%s",
            task.id,
            task.status,
            task.attempts,
            task.max_attempts,
            task.correlation_id or "-",
        )
    if recovered:
        db.commit()
    return recovered


def _atomic_claim_task(
    db: Session,
    task_id: int,
    *,
    now: datetime.datetime,
    lease_seconds: int,
) -> bool:
    """Atomically transition a queued (or stale-locked) task into processing."""
    lease_until = now + datetime.timedelta(seconds=max(10, lease_seconds))
    stmt = (
        update(ScreeningTask)
        .where(
            and_(
                ScreeningTask.id == task_id,
                or_(
                    ScreeningTask.status == "queued",
                    and_(
                        ScreeningTask.status == "processing",
                        ScreeningTask.locked_until.isnot(None),
                        ScreeningTask.locked_until < now,
                    ),
                ),
            )
        )
        .values(
            status="processing",
            attempts=ScreeningTask.attempts + 1,
            started_at=now,
            locked_until=lease_until,
            updated_at=now,
        )
    )
    res = db.execute(stmt)
    db.commit()
    return (res.rowcount or 0) == 1


def claim_next_task(
    db: Session,
    *,
    lease_seconds: Optional[int] = None,
    redis_client: Any = None,
) -> Optional[ScreeningTask]:
    """Claim the next eligible queued task using Redis hint or DB polling."""
    lease = (
        max(10, int(lease_seconds))
        if lease_seconds is not None
        else _get_int_setting("TASK_LEASE_SECONDS", 180, minimum=10, maximum=1800)
    )
    now = datetime.datetime.utcnow()

    # 1. Try Redis queue hint first when available
    hint_id = _pop_task_id_from_redis(redis_client=redis_client)
    if hint_id is not None and _atomic_claim_task(db, hint_id, now=now, lease_seconds=lease):
        return db.query(ScreeningTask).filter(ScreeningTask.id == hint_id).first()

    # 2. Fall back to DB poll for oldest queued or stale-lease task
    candidates = (
        db.query(ScreeningTask.id)
        .filter(
            or_(
                ScreeningTask.status == "queued",
                and_(
                    ScreeningTask.status == "processing",
                    ScreeningTask.locked_until.isnot(None),
                    ScreeningTask.locked_until < now,
                ),
            )
        )
        .order_by(ScreeningTask.created_at.asc(), ScreeningTask.id.asc())
        .limit(5)
        .all()
    )
    for (cand_id,) in candidates:
        if _atomic_claim_task(db, cand_id, now=now, lease_seconds=lease):
            return db.query(ScreeningTask).filter(ScreeningTask.id == cand_id).first()

    return None


async def execute_claimed_task(
    db: Session,
    task: ScreeningTask,
    *,
    timeout_seconds: Optional[float] = None,
    redis_client: Any = None,
) -> ScreeningTask:
    """Execute a claimed ScreeningTask with timeout, persistence, retry, and cleanup."""
    from backend.services.pipeline import PersistenceStage
    from backend.services.screening_service import screen_resumes

    timeout = (
        max(0.05, float(timeout_seconds))
        if timeout_seconds is not None
        else float(_get_int_setting("TASK_EXECUTION_TIMEOUT_SECONDS", 120, minimum=1, maximum=900))
    )
    started = time.monotonic()
    task_id = task.id
    recruiter_id = task.recruiter_id
    corr_id = task.correlation_id or "-"

    logger.info(
        "TASK_EVENT event=started task_id=%d recruiter_id=%d attempts=%d/%d correlation_id=%s",
        task_id,
        recruiter_id,
        task.attempts,
        task.max_attempts,
        corr_id,
    )

    try:
        payload = task.task_payload or {}
        resumes_items = payload.get("resumes") if isinstance(payload, dict) else None
        if not resumes_items:
            raise ValueError("Task payload is missing resume inputs.")

        resumes_data = [
            {
                "filename": item.get("filename", "resume"),
                "content": b"",
                "raw_text": item.get("raw_text", ""),
            }
            for item in resumes_items
        ]

        results = await asyncio.wait_for(
            screen_resumes(
                task.job_description,
                resumes_data,
                db=db,
                profile_id=task.profile_id,
                custom_scoring_config=task.custom_scoring_config,
                include_recommendations=False,
            ),
            timeout=timeout,
        )

        # Persist Resume + ScanResult rows when a JD link exists
        if task.jd_id is not None:
            persist_stage = PersistenceStage(db)
            batch_args = []
            for cand in results.get("results", []):
                pipeline_ctx = cand.get("pipeline_context")
                if cand.get("status") == "error" or not pipeline_ctx:
                    continue
                batch_args.append(
                    {
                        "arg": pipeline_ctx,
                        "kwargs": {
                            "candidate_id": None,
                            "version": 1,
                            "label": None,
                            "label_source": "SYSTEM",
                            "job_description_id": task.jd_id,
                            "ats_score": cand["similarity_score"],
                            "elapsed_ms": int((time.monotonic() - started) * 1000),
                        },
                    }
                )
            if batch_args:
                batch_results = persist_stage.execute_batch(batch_args)
                for res in batch_results:
                    event = res.event if hasattr(res, "event") else res
                    if event.status != "success":
                        raise RuntimeError(f"Persistence failed: {event.error_message or 'unknown error'}")

        clean_ranked = sanitize_ranked_results_for_recruiter(results.get("results", []))
        now = datetime.datetime.utcnow()

        refreshed = db.query(ScreeningTask).filter(ScreeningTask.id == task_id).first()
        if refreshed is None:
            raise RuntimeError("ScreeningTask disappeared during execution")
        refreshed.ranked_results = clean_ranked
        refreshed.status = "completed"
        refreshed.error_message = None
        refreshed.task_payload = None  # Minimize retained PII once completed
        refreshed.completed_at = now
        refreshed.locked_until = None
        refreshed.updated_at = now
        db.commit()
        db.refresh(refreshed)

        invalidate_recruiter_dashboard(recruiter_id)
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.info(
            "TASK_EVENT event=completed task_id=%d recruiter_id=%d duration_ms=%d correlation_id=%s",
            task_id,
            recruiter_id,
            duration_ms,
            corr_id,
        )
        return refreshed

    except Exception as exc:
        db.rollback()
        duration_ms = int((time.monotonic() - started) * 1000)
        if isinstance(exc, asyncio.TimeoutError):
            safe_error = f"Task timed out after {timeout:.1f}s."
        else:
            safe_error = f"{type(exc).__name__}: {sanitize_log_value(str(exc), max_len=300)}"

        now = datetime.datetime.utcnow()
        refreshed = db.query(ScreeningTask).filter(ScreeningTask.id == task_id).first()
        if refreshed is None:
            return task

        if refreshed.attempts < refreshed.max_attempts:
            refreshed.status = "queued"
            refreshed.error_message = safe_error
            refreshed.locked_until = None
            refreshed.updated_at = now
            db.commit()
            db.refresh(refreshed)
            _push_task_id_to_redis(refreshed.id, redis_client=redis_client)
            logger.warning(
                "TASK_EVENT event=retry_scheduled task_id=%d attempts=%d/%d duration_ms=%d error=%s correlation_id=%s",
                task_id,
                refreshed.attempts,
                refreshed.max_attempts,
                duration_ms,
                safe_error,
                corr_id,
            )
        else:
            refreshed.status = "failed"
            refreshed.error_message = safe_error
            refreshed.task_payload = None  # Clear transient PII on terminal failure
            refreshed.completed_at = now
            refreshed.locked_until = None
            refreshed.updated_at = now
            db.commit()
            db.refresh(refreshed)
            logger.error(
                "TASK_EVENT event=failed task_id=%d attempts=%d/%d duration_ms=%d error=%s correlation_id=%s",
                task_id,
                refreshed.attempts,
                refreshed.max_attempts,
                duration_ms,
                safe_error,
                corr_id,
            )
        return refreshed


def get_task_for_recruiter(db: Session, *, task_id: int, recruiter_id: int) -> Optional[ScreeningTask]:
    """Fetch a ScreeningTask strictly owned by the given recruiter."""
    return (
        db.query(ScreeningTask)
        .filter(ScreeningTask.id == task_id, ScreeningTask.recruiter_id == recruiter_id)
        .first()
    )


def serialize_task_status(task: ScreeningTask) -> Dict[str, Any]:
    """Serialize task lifecycle status and results (when completed) for API callers."""
    payload: Dict[str, Any] = {
        "task_id": task.id,
        "status": task.status or "completed",
        "role": task.role,
        "resume_count": task.resume_count,
        "attempts": task.attempts,
        "max_attempts": task.max_attempts,
        "error_message": task.error_message,
        "correlation_id": task.correlation_id,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
    }
    if task.status == "completed":
        payload["results"] = sanitize_ranked_results_for_recruiter(task.ranked_results or [])
    return payload
