"""Tests for durable background screening tasks, worker, retries, and Alembic migration."""

from __future__ import annotations

import asyncio
import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from backend.database.database import Base
from backend.models.enums import CompanyType, UserRole
from backend.models.models import JobDescription, RecruiterProfile, ScreeningTask, User
from backend.services.idempotency import idempotency_service
from backend.services.task_queue import (
    claim_next_task,
    enqueue_screening_task,
    execute_claimed_task,
    get_task_for_recruiter,
    recover_stale_tasks,
    serialize_task_status,
)
from backend.worker import process_one_task


class _FakeQueueRedis:
    def __init__(self, fail: bool = False):
        self.items: list[str] = []
        self.fail = fail

    def lpush(self, _queue: str, value: str):
        if self.fail:
            raise ConnectionError("redis unavailable")
        self.items.insert(0, value)
        return len(self.items)

    def rpop(self, _queue: str):
        if self.fail:
            raise ConnectionError("redis unavailable")
        return self.items.pop() if self.items else None


@pytest.fixture(autouse=True)
def _reset_idem():
    idempotency_service.reset_for_tests()
    yield
    idempotency_service.reset_for_tests()


def _make_recruiter(db, uid: str, email: str) -> User:
    u = User(firebase_uid=uid, email=email, role=UserRole.RECRUITER, profile_completed=True)
    db.add(u)
    db.flush()
    db.add(RecruiterProfile(user_id=u.id, company_name="Co", company_type=CompanyType.STARTUP, hiring_domain="Eng"))
    db.commit()
    db.refresh(u)
    return u


def test_alembic_migration_4a9b2c1d5e31_upgrade_downgrade_sqlite(tmp_path):
    import logging

    app_logger = logging.getLogger("resume_screener")
    prev_disabled = app_logger.disabled
    prev_level = app_logger.level
    db_file = tmp_path / "mig_test.db"
    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    try:
        # Create pre-4a9b2c1d5e31 tables directly on SQLite (earlier PG migrations use ALTER COLUMN without batch mode)
        eng = create_engine(f"sqlite:///{db_file}")
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL, profile_completed BOOLEAN DEFAULT 0, created_at DATETIME)"))
            conn.execute(text("CREATE TABLE job_descriptions (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, title VARCHAR(255), description TEXT NOT NULL)"))
            conn.execute(
                text(
                    "CREATE TABLE screening_tasks ("
                    "id INTEGER PRIMARY KEY, recruiter_id INTEGER NOT NULL, role VARCHAR(255) NOT NULL, "
                    "job_description TEXT NOT NULL, resume_count INTEGER NOT NULL DEFAULT 0, "
                    "ranked_results JSON NOT NULL, created_at DATETIME NOT NULL)"
                )
            )
            conn.execute(text("INSERT INTO users (id, email, profile_completed, created_at) VALUES (1, 'old@test.local', 1, CURRENT_TIMESTAMP)"))
            conn.execute(
                text(
                    "INSERT INTO screening_tasks (recruiter_id, role, job_description, resume_count, ranked_results, created_at) "
                    "VALUES (1, 'Legacy Role', 'Legacy JD', 1, '[]', CURRENT_TIMESTAMP)"
                )
            )
        eng.dispose()
        command.stamp(cfg, "3f8a9c1d4e20")

        # Upgrade to head (4a9b2c1d5e31)
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{db_file}")
        cols = {c["name"] for c in inspect(eng).get_columns("screening_tasks")}
        assert {"status", "attempts", "max_attempts", "error_message", "correlation_id", "task_payload", "locked_until", "jd_id"}.issubset(cols)
        with eng.connect() as conn:
            row = conn.execute(text("SELECT status, attempts, max_attempts FROM screening_tasks")).first()
            assert row == ("completed", 0, 3)
        eng.dispose()

        # Downgrade back to 3f8a9c1d4e20 cleanly
        command.downgrade(cfg, "3f8a9c1d4e20")
        eng = create_engine(f"sqlite:///{db_file}")
        cols_after = {c["name"] for c in inspect(eng).get_columns("screening_tasks")}
        assert "status" not in cols_after
        assert "task_payload" not in cols_after
        eng.dispose()

        # Re-upgrade to head
        command.upgrade(cfg, "head")
    finally:
        # Alembic's fileConfig disables existing loggers by default; restore app logger state.
        app_logger.disabled = prev_disabled
        app_logger.setLevel(prev_level)


@pytest.mark.anyio
async def test_task_lifecycle_redis_hint_and_payload_cleanup(db_session):
    rec = _make_recruiter(db_session, "bg-rec-1", "bg1@test.local")
    jd = JobDescription(owner_id=rec.id, title="SWE", description="Need Python and FastAPI", is_archived=False)
    db_session.add(jd)
    db_session.commit()

    fake_redis = _FakeQueueRedis()
    task = enqueue_screening_task(
        db_session,
        recruiter_id=rec.id,
        role="Backend SWE",
        job_description="Need Python and FastAPI",
        resumes_payload=[{"filename": "cv.pdf", "raw_text": "Jane Doe confidential raw text"}],
        jd_id=jd.id,
        correlation_id="corr-test-001",
        redis_client=fake_redis,
    )
    assert task.status == "queued"
    assert task.correlation_id == "corr-test-001"
    assert fake_redis.items == [str(task.id)]

    claimed = claim_next_task(db_session, lease_seconds=60, redis_client=fake_redis)
    assert claimed is not None and claimed.id == task.id
    assert claimed.status == "processing"
    assert claimed.attempts == 1
    assert claimed.locked_until is not None

    # Second claim sees nothing left
    assert claim_next_task(db_session, lease_seconds=60, redis_client=fake_redis) is None

    async def fake_screen(job_desc, resumes, **kwargs):
        return {
            "results": [
                {
                    "rank": 1,
                    "name": "Jane Doe",
                    "email": "jane@test.local",
                    "similarity_score": 91.0,
                    "analysis_metadata": {
                        "profile_name": "Default",
                        "recommendations": {"list": [{"title": "SECRET CANDIDATE REC"}]},
                    },
                    "pipeline_context": None,
                }
            ]
        }

    with patch("backend.services.screening_service.screen_resumes", side_effect=fake_screen):
        done = await execute_claimed_task(db_session, claimed, timeout_seconds=5.0, redis_client=fake_redis)

    assert done.status == "completed"
    assert done.completed_at is not None
    assert done.locked_until is None
    assert done.task_payload is None  # Transient raw resume text cleared!
    assert len(done.ranked_results) == 1
    assert "recommendations" not in done.ranked_results[0]["analysis_metadata"]

    serialized = serialize_task_status(done)
    assert serialized["status"] == "completed"
    assert serialized["correlation_id"] == "corr-test-001"
    assert len(serialized["results"]) == 1


@pytest.mark.anyio
async def test_task_retries_timeout_and_stale_recovery(db_session):
    rec = _make_recruiter(db_session, "bg-rec-2", "bg2@test.local")

    # 1. Retry then terminal failure clears task_payload
    task = enqueue_screening_task(
        db_session,
        recruiter_id=rec.id,
        role="Data Eng",
        job_description="Need SQL",
        resumes_payload=[{"filename": "cv.pdf", "raw_text": "Private resume text"}],
        max_attempts=2,
    )

    async def always_timeout(*args, **kwargs):
        await asyncio.sleep(0.5)

    with patch("backend.services.screening_service.screen_resumes", side_effect=always_timeout):
        c1 = claim_next_task(db_session, lease_seconds=60)
        assert c1 is not None
        r1 = await execute_claimed_task(db_session, c1, timeout_seconds=0.05)
        assert r1.status == "queued"
        assert r1.attempts == 1
        assert "timed out" in (r1.error_message or "").lower()
        assert r1.task_payload is not None  # Kept for retry

        c2 = claim_next_task(db_session, lease_seconds=60)
        assert c2 is not None
        r2 = await execute_claimed_task(db_session, c2, timeout_seconds=0.05)
        assert r2.status == "failed"
        assert r2.attempts == 2
        assert r2.task_payload is None  # Cleared on terminal failure

    # 2. Stale lease recovery
    stale_q = enqueue_screening_task(
        db_session,
        recruiter_id=rec.id,
        role="ML Eng",
        job_description="Need PyTorch",
        resumes_payload=[{"filename": "ml.pdf", "raw_text": "ML text"}],
        max_attempts=2,
    )
    stale_q.status = "processing"
    stale_q.attempts = 1
    stale_q.locked_until = datetime.datetime.utcnow() - datetime.timedelta(seconds=30)
    db_session.commit()

    assert recover_stale_tasks(db_session) == 1
    db_session.refresh(stale_q)
    assert stale_q.status == "queued"
    assert stale_q.locked_until is None

    # Stale task already at max_attempts transitions to failed and clears payload
    stale_q.status = "processing"
    stale_q.attempts = 2
    stale_q.locked_until = datetime.datetime.utcnow() - datetime.timedelta(seconds=30)
    db_session.commit()
    assert recover_stale_tasks(db_session) == 1
    db_session.refresh(stale_q)
    assert stale_q.status == "failed"
    assert stale_q.task_payload is None


def test_worker_process_one_task_db_poll_fallback(tmp_path):
    db_file = tmp_path / "worker.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    Base.metadata.create_all(bind=eng)

    db = SessionLocal()
    try:
        rec = _make_recruiter(db, "wk-rec", "wk@test.local")
        rec_id = rec.id
        task = enqueue_screening_task(
            db,
            recruiter_id=rec_id,
            role="Platform Eng",
            job_description="Need Kubernetes",
            resumes_payload=[{"filename": "p.pdf", "raw_text": "Kubernetes engineer"}],
            redis_client=_FakeQueueRedis(fail=True),  # Push fails -> falls back to DB polling!
        )
        task_id = task.id
    finally:
        db.close()

    async def fake_screen(jd, resumes, **kwargs):
        return {
            "results": [
                {"rank": 1, "name": "Ops User", "email": "ops@test.local", "similarity_score": 84.0, "analysis_metadata": {}}
            ]
        }

    with patch("backend.services.screening_service.screen_resumes", side_effect=fake_screen):
        processed_id = process_one_task(
            session_factory=SessionLocal,
            redis_client=_FakeQueueRedis(fail=True),
        )
    assert processed_id == task_id

    db = SessionLocal()
    try:
        finished = get_task_for_recruiter(db, task_id=task_id, recruiter_id=rec_id)
        assert finished is not None and finished.status == "completed"
        assert finished.task_payload is None
    finally:
        db.close()
        eng.dispose()


def test_async_task_api_ownership_and_history_isolation(client, db_session):
    rec_a = _make_recruiter(db_session, "api-rec-a", "reca@test.local")
    rec_b = _make_recruiter(db_session, "api-rec-b", "recb@test.local")

    with (
        patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "api-rec-a", "email": "reca@test.local"}),
        patch("backend.routers.recruiter.parse_document_text", return_value="Python and SQL developer"),
    ):
        hdr = {"Authorization": "Bearer fake", "X-Request-ID": "req-async-42"}
        resp = client.post(
            "/api/recruiter/tasks",
            headers=hdr,
            data={"job_description": "Hiring Python developer", "role": "Python Dev"},
            files={"resumes": ("cv.pdf", BytesIO(b"%PDF-1.4 valid"), "application/pdf")},
        )
        assert resp.status_code == 202
        body = resp.json()
        task_id = body["task_id"]
        assert body["status"] == "queued"
        assert body["correlation_id"] == "req-async-42"

        # Queued task visible in /tasks, NOT leaked into completed-only /history
        tasks_list = client.get("/api/recruiter/tasks", headers=hdr)
        assert tasks_list.status_code == 200
        assert any(t["task_id"] == task_id for t in tasks_list.json())

        hist_list = client.get("/api/recruiter/history", headers=hdr)
        assert hist_list.status_code == 200
        assert all(t["id"] != task_id for t in hist_list.json())

        # Owner can read status
        st = client.get(f"/api/recruiter/tasks/{task_id}", headers=hdr)
        assert st.status_code == 200
        assert st.json()["status"] == "queued"

        # Invalid status filter returns 400
        assert client.get("/api/recruiter/tasks?status=bogus", headers=hdr).status_code == 400

    # Recruiter B gets 404 (IDOR protection)
    with patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "api-rec-b", "email": "recb@test.local"}):
        hdr_b = {"Authorization": "Bearer fake"}
        assert client.get(f"/api/recruiter/tasks/{task_id}", headers=hdr_b).status_code == 404
        assert client.get("/api/recruiter/tasks", headers=hdr_b).json() == []
