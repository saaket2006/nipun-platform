import datetime
import logging
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.database.database import get_db
from backend.dependencies.auth_deps import get_current_user, require_candidate
from backend.logging_config import (
    sanitize_log_value,
    mask_email,
    log_security_event,
)
from backend.models.enums import UserRole, ResumeStatus
from backend.models.models import User, Resume, ScanResult
from backend.dependencies.auth_utils import get_password_hash
from backend.limiter import limiter


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def capture_app_logs():
    app_logger = logging.getLogger("resume_screener")
    handler = _ListHandler()
    app_logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        app_logger.removeHandler(handler)


@pytest.fixture(autouse=True)
def _reset_limiter_storage():
    try:
        limiter._storage.reset()
    except Exception:
        pass
    yield
    try:
        limiter._storage.reset()
    except Exception:
        pass


def test_sanitize_log_value_strips_newlines_control_chars_and_ansi():
    raw = "hello\r\nFAKE_LOG: admin\x1b[31mRED\x1b[0m\x00\t!"
    cleaned = sanitize_log_value(raw)
    assert "\r" not in cleaned
    assert "\n" not in cleaned
    assert "\x1b" not in cleaned
    assert "\x00" not in cleaned
    assert "\t" not in cleaned
    assert "FAKE_LOG: admin" in cleaned
    assert "RED" in cleaned


def test_sanitize_log_value_truncates_and_handles_none():
    assert sanitize_log_value(None) == ""
    long_text = "a" * 300
    assert len(sanitize_log_value(long_text)) == 200
    assert sanitize_log_value(long_text, max_len=15) == "a" * 15


def test_mask_email_variants_and_injection_safety():
    assert mask_email("user@example.com") == "u***@example.com"
    assert mask_email("a@b.com") == "a***@b.com"
    assert mask_email("") == "<unknown>"
    assert mask_email(None) == "<unknown>"
    assert mask_email("not-an-email") == "***"

    injected = "attacker\r\n@evil.example\x1b[31m"
    masked = mask_email(injected)
    assert "\r" not in masked
    assert "\n" not in masked
    assert "\x1b" not in masked
    assert masked == "a***@evil.example"


def test_log_security_event_masks_email_and_sanitizes_fields(capture_app_logs):
    log_security_event(
        "auth_failed\r\n",
        level=logging.WARNING,
        user_id=42,
        email="secret.person@corp.example",
        detail="bad\ntoken\x1b[33m",
        ip="127.0.0.1\r",
    )

    messages = [r.getMessage() for r in capture_app_logs]
    assert len(messages) == 1
    msg = messages[0]
    assert "SECURITY_EVENT event=auth_failed" in msg
    assert "user_id=42" in msg
    assert "email=s***@corp.example" in msg
    assert "secret.person@corp.example" not in msg
    assert "\r" not in msg
    assert "\n" not in msg
    assert "\x1b" not in msg


def test_forgot_password_logs_masked_email_never_raw(client, capture_app_logs):
    target_email = "sensitive.candidate@example.com"
    resp = client.post("/api/auth/forgot-password", json={"email": target_email})
    assert resp.status_code == 200

    all_logs = "\n".join(r.getMessage() for r in capture_app_logs)
    assert target_email not in all_logs
    assert "s***@example.com" in all_logs


def test_get_profile_logs_masked_email_never_raw(db_session, capture_app_logs):
    user = User(
        email="private.recruiter@example.com",
        hashed_password=get_password_hash("StrongPass123!"),
        role=UserRole.RECRUITER,
        profile_completed=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        with TestClient(app) as client:
            resp = client.get("/api/profile")
        assert resp.status_code == 200
    finally:
        app.dependency_overrides.clear()

    all_logs = "\n".join(r.getMessage() for r in capture_app_logs)
    assert "private.recruiter@example.com" not in all_logs
    assert "p***@example.com" in all_logs
    assert f"user_id={user.id}" in all_logs


def test_soft_deleted_resumes_excluded_from_all_candidate_endpoints(db_session):
    candidate = User(
        email="cand.retention@example.com",
        hashed_password=get_password_hash("StrongPass123!"),
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(candidate)
    db_session.commit()
    db_session.refresh(candidate)

    active_resume = Resume(
        candidate_id=candidate.id,
        original_filename="active_v1.pdf",
        file_type="pdf",
        extracted_text="Python FastAPI",
        version=1,
        label="Version 1",
        status=ResumeStatus.ACTIVE,
    )
    deleted_resume = Resume(
        candidate_id=candidate.id,
        original_filename="deleted_v2.pdf",
        file_type="pdf",
        extracted_text="Python FastAPI Docker",
        version=2,
        label="Version 2",
        status=ResumeStatus.DELETED,
    )
    db_session.add_all([active_resume, deleted_resume])
    db_session.commit()
    db_session.refresh(active_resume)
    db_session.refresh(deleted_resume)

    now = datetime.datetime.utcnow()
    active_scan = ScanResult(
        resume_id=active_resume.id,
        ats_score=72.5,
        analysis_metadata={},
        created_at=now - datetime.timedelta(hours=1),
    )
    deleted_scan = ScanResult(
        resume_id=deleted_resume.id,
        ats_score=95.0,
        analysis_metadata={},
        created_at=now,
    )
    db_session.add_all([active_scan, deleted_scan])
    db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[require_candidate] = lambda: candidate
    try:
        with TestClient(app) as client:
            list_resp = client.get("/api/candidate/resumes")
            assert list_resp.status_code == 200
            ids = [item["id"] for item in list_resp.json()]
            assert ids == [active_resume.id]

            detail_resp = client.get(f"/api/candidate/resumes/{deleted_resume.id}")
            assert detail_resp.status_code == 404

            compare_resp = client.get(
                f"/api/candidate/resumes/compare?v1={active_resume.id}&v2={deleted_resume.id}"
            )
            assert compare_resp.status_code == 404

            delete_resp = client.delete(f"/api/candidate/resumes/{deleted_resume.id}")
            assert delete_resp.status_code == 404

            stats_resp = client.get("/api/candidate/stats")
            assert stats_resp.status_code == 200
            assert stats_resp.json()["latest_ats_score"] == 72.5
    finally:
        app.dependency_overrides.clear()
