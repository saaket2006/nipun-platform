"""Tests for backend/services/idempotency.py and duplicate-submission protection."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest

from backend.models.enums import UserRole
from backend.models.models import CandidateProfile, RecruiterProfile, User
from backend.models.enums import CompanyType
from backend.services.idempotency import (
    IdempotencyService,
    build_idempotency_scope_key,
    compute_submission_hash,
    idempotency_service,
    validate_idempotency_key,
)


class _FakeAtomicRedis:
    """Minimal fake Redis supporting atomic SET NX EX, GET, SET, DELETE."""

    def __init__(self, fail: bool = False):
        self.store: dict[str, tuple[str, int | None]] = {}
        self.fail = fail

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        if self.fail:
            raise ConnectionError("redis://user:secret@localhost:6379/0 down")
        if nx and key in self.store:
            return False
        self.store[key] = (value, ex)
        return True

    def get(self, key: str):
        if self.fail:
            raise ConnectionError("redis down")
        item = self.store.get(key)
        return item[0] if item else None

    def delete(self, key: str):
        if self.fail:
            raise ConnectionError("redis down")
        return 1 if self.store.pop(key, None) is not None else 0


@pytest.fixture(autouse=True)
def _reset_idem():
    from backend.limiter import limiter

    prev_enabled = limiter.enabled
    limiter.enabled = False
    idempotency_service.reset_for_tests()
    try:
        yield
    finally:
        limiter.enabled = prev_enabled
        idempotency_service.reset_for_tests()


def test_validate_idempotency_key():
    assert validate_idempotency_key(None) is None
    assert validate_idempotency_key("   ") is None
    assert validate_idempotency_key("req-12345678_abc:v1") == "req-12345678_abc:v1"

    with pytest.raises(ValueError):
        validate_idempotency_key("short")
    with pytest.raises(ValueError):
        validate_idempotency_key("bad\nheader\ninjection")
    with pytest.raises(ValueError):
        validate_idempotency_key("a" * 129)


def test_submission_hash_and_scope_isolation():
    h1 = compute_submission_hash(
        endpoint="candidate.process",
        job_description="Need Python",
        files=[("resume.pdf", b"%PDF-1.4 v1")],
        extra={"label": "Backend v1"},
    )
    h1_ws = compute_submission_hash(
        endpoint="candidate.process",
        job_description="  Need Python  \n",
        files=[("resume.pdf", b"%PDF-1.4 v1")],
        extra={"label": "Backend v1"},
    )
    h_diff_label = compute_submission_hash(
        endpoint="candidate.process",
        job_description="Need Python",
        files=[("resume.pdf", b"%PDF-1.4 v1")],
        extra={"label": "Backend v2"},
    )
    h_diff_jd = compute_submission_hash(
        endpoint="candidate.process",
        job_description="Need Rust",
        files=[("resume.pdf", b"%PDF-1.4 v1")],
        extra={"label": "Backend v1"},
    )
    h_diff_file = compute_submission_hash(
        endpoint="candidate.process",
        job_description="Need Python",
        files=[("resume.pdf", b"%PDF-1.4 v2")],
        extra={"label": "Backend v1"},
    )

    assert h1 == h1_ws
    assert len({h1, h_diff_label, h_diff_jd, h_diff_file}) == 4

    s_u1 = build_idempotency_scope_key(user_id=1, endpoint="candidate.process", content_hash=h1)
    s_u2 = build_idempotency_scope_key(user_id=2, endpoint="candidate.process", content_hash=h1)
    s_rec = build_idempotency_scope_key(user_id=1, endpoint="recruiter.process", content_hash=h1)
    assert len({s_u1, s_u2, s_rec}) == 3


def test_concurrent_race_only_one_acquires():
    svc = IdempotencyService()
    key = build_idempotency_scope_key(user_id=1, endpoint="recruiter.process", content_hash="abc123")

    def _try_acquire(_idx):
        return svc.acquire(key, in_flight_ttl_seconds=30)

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(_try_acquire, range(8)))

    acquired = [c for c in claims if c.acquired]
    blocked = [c for c in claims if not c.acquired and c.in_progress]
    assert len(acquired) == 1
    assert len(blocked) == 7

    # Complete stores replay payload; subsequent caller gets replay
    assert svc.complete(key, {"results": [{"rank": 1}]}, status_code=200, ttl_seconds=60)
    replay = svc.acquire(key)
    assert not replay.acquired
    assert replay.is_replay
    assert replay.response_payload == {"results": [{"rank": 1}]}

    # Release clears lease so a new attempt acquires
    svc.release(key)
    after_release = svc.acquire(key)
    assert after_release.acquired


def test_redis_idempotency_and_fail_open(monkeypatch):
    from backend.config import settings
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
    fake = _FakeAtomicRedis()
    idempotency_service.set_redis_client_for_tests(fake, url="redis://localhost:6379/0")

    key = build_idempotency_scope_key(user_id=5, endpoint="candidate.process", content_hash="deadbeef")
    c1 = idempotency_service.acquire(key)
    c2 = idempotency_service.acquire(key)
    assert c1.acquired is True
    assert c2.acquired is False and c2.in_progress is True

    assert idempotency_service.complete(key, {"ok": True}, status_code=200, ttl_seconds=30)
    c3 = idempotency_service.acquire(key)
    assert c3.is_replay is True and c3.response_payload == {"ok": True}

    # Outage fails open cleanly without blocking legitimate submissions
    fake_down = _FakeAtomicRedis(fail=True)
    idempotency_service.set_redis_client_for_tests(fake_down, url="redis://localhost:6379/0")
    outage_key = build_idempotency_scope_key(user_id=5, endpoint="candidate.process", content_hash="outagecheck")
    c4 = idempotency_service.acquire(outage_key)
    assert c4.acquired is True


def test_candidate_process_replay_conflict_and_distinct_label(client, db_session):
    cand = User(firebase_uid="idem-cand", email="idem-cand@test.local", role=UserRole.CANDIDATE, profile_completed=True)
    db_session.add(cand)
    db_session.flush()
    db_session.add(CandidateProfile(user_id=cand.id, current_status="Employed", field_of_study="CS", current_domain="Backend"))
    db_session.commit()

    call_count = {"n": 0}

    async def fake_screen(jd, resumes, **kwargs):
        call_count["n"] += 1
        return {
            "results": [
                {
                    "filename": resumes[0]["filename"],
                    "name": "Alex Candidate",
                    "email": "alex@test.local",
                    "similarity_score": 81.0,
                    "status": "success",
                    "analysis_metadata": {"xai": {}, "recommendations": {"list": []}},
                    "pipeline_context": MagicMock(),
                }
            ],
            "jd_skills": ["python"],
        }

    mock_stage = MagicMock()
    mock_stage.execute.return_value = MagicMock(status="success", resume_id=101, scan_result_id=202)

    with (
        patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "idem-cand", "email": "idem-cand@test.local"}),
        patch("backend.routers.candidate.parse_document_text", return_value="Python developer with 4 years experience"),
        patch("backend.routers.candidate.screen_resumes", side_effect=fake_screen),
        patch("backend.services.pipeline.PersistenceStage", return_value=mock_stage),
    ):
        hdr = {"Authorization": "Bearer fake"}
        r1 = client.post(
            "/api/candidate/process",
            headers=hdr,
            data={"job_description": "Seeking Python engineer", "label": "v1-backend"},
            files={"resume": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r1.status_code == 200
        assert r1.headers.get("X-Idempotent-Replay") is None
        assert call_count["n"] == 1

        # Exact duplicate within TTL -> replayed without re-running screen_resumes
        r2 = client.post(
            "/api/candidate/process",
            headers=hdr,
            data={"job_description": "Seeking Python engineer", "label": "v1-backend"},
            files={"resume": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r2.status_code == 200
        assert r2.headers.get("X-Idempotent-Replay") == "true"
        assert call_count["n"] == 1

        # Distinct label -> legitimate new resume version, runs fresh screening!
        r3 = client.post(
            "/api/candidate/process",
            headers=hdr,
            data={"job_description": "Seeking Python engineer", "label": "v2-platform"},
            files={"resume": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r3.status_code == 200
        assert r3.headers.get("X-Idempotent-Replay") is None
        assert call_count["n"] == 2

        # Invalid Idempotency-Key header -> 400
        r4 = client.post(
            "/api/candidate/process",
            headers={**hdr, "Idempotency-Key": "x"},
            data={"job_description": "Seeking Python engineer"},
            files={"resume": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r4.status_code == 400

        # In-flight conflict -> 409
        conflict_key = build_idempotency_scope_key(
            user_id=cand.id,
            endpoint="candidate.process",
            content_hash="unused",
            client_key="custom-key-12345",
        )
        assert idempotency_service.acquire(conflict_key).acquired is True
        r5 = client.post(
            "/api/candidate/process",
            headers={**hdr, "Idempotency-Key": "custom-key-12345"},
            data={"job_description": "Seeking Python engineer"},
            files={"resume": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r5.status_code == 409


def test_recruiter_process_releases_lease_on_failure(client, db_session):
    rec = User(firebase_uid="idem-rec", email="idem-rec@test.local", role=UserRole.RECRUITER, profile_completed=True)
    db_session.add(rec)
    db_session.flush()
    db_session.add(RecruiterProfile(user_id=rec.id, company_name="Acme", company_type=CompanyType.STARTUP, hiring_domain="Eng"))
    db_session.commit()

    attempts = {"n": 0}

    async def flaky_screen(jd, resumes, **kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("transient boom")
        return {
            "results": [
                {
                    "filename": resumes[0]["filename"],
                    "name": "Sam Candidate",
                    "email": "sam@test.local",
                    "similarity_score": 77.0,
                    "rank": 1,
                    "status": "success",
                    "analysis_metadata": {"profile_name": "Default"},
                    "pipeline_context": MagicMock(),
                }
            ],
            "jd_skills": ["python"],
        }

    mock_stage = MagicMock()
    mock_res = MagicMock(status="success")
    mock_res.event = MagicMock(status="success")
    mock_stage.execute_batch.return_value = [mock_res]

    with (
        patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "idem-rec", "email": "idem-rec@test.local"}),
        patch("backend.routers.recruiter.screen_resumes", side_effect=flaky_screen),
        patch("backend.services.pipeline.PersistenceStage", return_value=mock_stage),
    ):
        hdr = {"Authorization": "Bearer fake"}
        r1 = client.post(
            "/api/recruiter/process",
            headers=hdr,
            data={"job_description": "Seeking backend developer"},
            files={"resumes": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r1.status_code == 500

        # Retry succeeds immediately because failed run released the idempotency lease
        r2 = client.post(
            "/api/recruiter/process",
            headers=hdr,
            data={"job_description": "Seeking backend developer"},
            files={"resumes": ("cv.pdf", BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        assert r2.status_code == 200
        assert attempts["n"] == 2
