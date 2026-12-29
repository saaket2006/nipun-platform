"""Background worker process for Nipun durable screening tasks.

Usage:
    python -m backend.worker
    python -m backend.worker --once
    python -m backend.worker --poll-interval 1.5 --max-jobs 10

Works seamlessly with Redis queue acceleration when REDIS_URL is configured,
or directly via DB polling on PostgreSQL/SQLite when Redis is absent.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
import time
from typing import Optional

from backend.config import settings
from backend.database.database import SessionLocal
from backend.logging_config import setup_logging
from backend.services.task_queue import (
    claim_next_task,
    execute_claimed_task,
    recover_stale_tasks,
)

logger = logging.getLogger("resume_screener")

_shutdown_requested = False


def _handle_shutdown_signal(signum: int, _frame) -> None:
    global _shutdown_requested
    _shutdown_requested = True
    logger.info("Worker received signal %s; finishing current task before exit.", signum)


def process_one_task(
    *,
    session_factory=SessionLocal,
    lease_seconds: Optional[int] = None,
    timeout_seconds: Optional[float] = None,
    redis_client=None,
) -> Optional[int]:
    """Recover stale locks, claim one eligible task, and execute it.

    Returns the processed task_id, or None when no task was available.
    """
    db = session_factory()
    try:
        recover_stale_tasks(db)
        task = claim_next_task(db, lease_seconds=lease_seconds, redis_client=redis_client)
        if task is None:
            return None
        task_id = task.id
        asyncio.run(
            execute_claimed_task(
                db,
                task,
                timeout_seconds=timeout_seconds,
                redis_client=redis_client,
            )
        )
        return task_id
    finally:
        db.close()


def run_worker(
    *,
    poll_interval: float = 2.0,
    once: bool = False,
    max_jobs: int = 0,
    lease_seconds: Optional[int] = None,
    timeout_seconds: Optional[float] = None,
) -> int:
    """Main worker loop. Returns count of processed tasks."""
    global _shutdown_requested
    _shutdown_requested = False
    setup_logging(settings.LOG_LEVEL)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_shutdown_signal)
        except (ValueError, OSError):
            pass

    safe_poll = max(0.1, min(float(poll_interval), 60.0))
    processed = 0
    mode = "redis+db" if os.getenv("REDIS_URL", "").strip() else "db_poll"
    logger.info(
        "Nipun screening worker started (mode=%s, poll_interval=%.1fs, once=%s, max_jobs=%d).",
        mode,
        safe_poll,
        once,
        max_jobs,
    )

    try:
        while not _shutdown_requested:
            try:
                task_id = process_one_task(
                    lease_seconds=lease_seconds,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as exc:
                logger.error("Worker iteration error (%s); continuing.", type(exc).__name__)
                task_id = None

            if task_id is not None:
                processed += 1
                if once or (max_jobs > 0 and processed >= max_jobs):
                    break
                continue

            if once:
                break
            time.sleep(safe_poll)
    finally:
        logger.info("Nipun screening worker stopped (processed=%d).", processed)

    return processed


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Nipun durable screening task worker")
    parser.add_argument("--once", action="store_true", help="Process at most one queued task and exit")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=float(os.getenv("WORKER_POLL_INTERVAL_SECONDS", "2.0")),
        help="Seconds to wait between empty polls",
    )
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=0,
        help="Optional maximum number of tasks to process before exiting (0 = unlimited)",
    )
    parser.add_argument(
        "--lease-seconds",
        type=int,
        default=None,
        help="Worker claim lease duration in seconds",
    )
    parser.add_argument(
        "--task-timeout",
        type=float,
        default=None,
        help="Per-task execution timeout in seconds",
    )
    args = parser.parse_args(argv)
    run_worker(
        poll_interval=args.poll_interval,
        once=args.once,
        max_jobs=args.max_jobs,
        lease_seconds=args.lease_seconds,
        timeout_seconds=args.task_timeout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
