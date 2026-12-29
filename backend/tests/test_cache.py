"""Tests for backend/services/cache.py and router caching/invalidation."""

from __future__ import annotations

import fnmatch
import logging
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database.database import Base, get_db
from backend.main import app
from backend.models.enums import CompanyType, ResumeStatus, UserRole
from backend.models.models import (
    JobDescription,
    JobDescriptionSnapshot,
    RecruiterProfile,
    Resume,
    ScanResult,
    ScoringProfile,
    User,
)
from backend.services.cache import (
    CacheService,
    build_cache_key,
    cache_service,
    deserialize_cache_value,
    get_cache_stats,
    invalidate_candidate_dashboard,
    invalidate_recruiter_dashboard,
    serialize_cache_value,
)
from fastapi.testclient import TestClient


class _FakeRedis:
    """Minimal in-memory fake Redis implementing the methods used by CacheService."""

    def __init__(self, fail: bool = False):
        self.store: dict[str, tuple[str, int | None]] = {}
        self.fail = fail
        self.calls: list[str] = []

    def _maybe_fail(self):
        if self.fail:
            raise ConnectionError("redis://user:supersecret@localhost:6379/0 refused")

    def get(self, key: str):
        self.calls.append(f"get:{key}")
        self._maybe_fail()
        item = self.store.get(key)
        return item[0] if item else None

    def set(self, key: str, value: str, ex: int | None = None):
        self.calls.append(f"set:{key}")
        self._maybe_fail()
        self.store[key] = (value, ex)
        return True

    def delete(self, *keys: str):
        self.calls.append(f"delete:{len(keys)}")
        self._maybe_fail()
        removed = 0
        for key in keys:
            if self.store.pop(key, None) is not None:
                removed += 1
        return removed

    def scan_iter(self, match: str = "*", count: int = 100):
        self.calls.append(f"scan:{match}")
        self._maybe_fail()
        for key in list(self.store.keys()):
            if fnmatch.fnmatch(key, match):
                yield key


@pytest.fixture(autouse=True)
def _reset_cache():
    cache_service.reset_for_tests()
    yield
    cache_service.reset_for_tests()


def test_build_cache_key_user_role_and_params_scoped():
    k1 = build_cache_key("stats", role="candidate", user_id=1, scope="latest")
    k2 = build_cache_key("stats", role="candidate", user_id=2, scope="latest")
    k3 = build_cache_key("stats", role="recruiter", user_id=1, scope="latest")
    k4 = build_cache_key("jobs", role="recruiter", user_id=1, scope="list", params={"include_archived": False})
    k5 = build_cache_key("jobs", role="recruiter", user_id=1, scope="list", params={"include_archived": True})

    assert len({k1, k2, k3, k4, k5}) == 5
    assert ":candidate:u1:" in k1
    assert ":recruiter:u1:" in k3

    with pytest.raises(ValueError):
        build_cache_key("stats", role="candidate", user_id=0)
    with pytest.raises(ValueError):
        build_cache_key("stats", role="candidate", user_id=-5)
    with pytest.raises(ValueError):
        build_cache_key("stats", role="candidate", user_id=True)  # type: ignore[arg-type]


def test_serialize_rejects_non_json_and_sensitive_keys():
    payload = {"score": 82.5, "counts": [1, 2, 3], "ok": True, "note": None}
    assert deserialize_cache_value(serialize_cache_value(payload)) == payload

    with pytest.raises(TypeError):
        serialize_cache_value({"raw": b"binary-resume-bytes"})
    with pytest.raises(TypeError):
        serialize_cache_value({"obj": object()})
    with pytest.raises(ValueError, match="forbidden sensitive field"):
        serialize_cache_value({"extracted_text": "Jane Doe SSN..."})
    with pytest.raises(ValueError, match="forbidden sensitive field"):
        serialize_cache_value({"nested": {"password": "secret"}})
    with pytest.raises(ValueError, match="maximum size"):
        serialize_cache_value({"data": "x" * 1024}, max_bytes=512)


def test_memory_cache_ttl_and_bounded_eviction(monkeypatch):
    from backend.config import settings
    monkeypatch.setenv("CACHE_FORCE_MEMORY", "true")
    monkeypatch.setattr(settings, "CACHE_FORCE_MEMORY", True, raising=False)
    monkeypatch.setenv("CACHE_MAX_MEMORY_ENTRIES", "16")
    svc = CacheService()

    # TTL clamping: non-positive or None still gets bounded positive TTL
    key = build_cache_key("stats", role="candidate", user_id=1)
    assert svc.set(key, {"v": 1}, ttl_seconds=1) is True
    assert svc.get(key) == {"v": 1}

    # Bounded eviction keeps store size <= 16
    for i in range(25):
        svc.set(build_cache_key("stats", role="candidate", user_id=i + 1), {"v": i}, ttl_seconds=60)
    stats = svc.get_stats()
    assert stats["memory_entries"] <= 16
    assert stats["memory_evictions"] >= 9

    # Expiry check
    short_key = build_cache_key("exp", role="candidate", user_id=99)
    svc._memory.set(short_key, '{"v": 2}', ttl_seconds=0.05)  # type: ignore[arg-type]
    assert svc.get(short_key) == {"v": 2}
    time.sleep(0.08)
    assert svc.get(short_key) is None


def test_redis_backend_operations_and_invalidation(monkeypatch):
    from backend.config import settings
    monkeypatch.setenv("REDIS_URL", "redis://user:secretpass@localhost:6379/0")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://user:secretpass@localhost:6379/0")
    fake = _FakeRedis()
    cache_service.set_redis_client_for_tests(fake, url="redis://user:secretpass@localhost:6379/0")

    k_stats = build_cache_key("recruiter_stats", role="recruiter", user_id=7, scope="summary")
    k_jobs_a = build_cache_key("recruiter_jobs", role="recruiter", user_id=7, scope="list", params={"include_archived": False})
    k_jobs_b = build_cache_key("recruiter_jobs", role="recruiter", user_id=7, scope="list", params={"include_archived": True})
    k_other = build_cache_key("recruiter_stats", role="recruiter", user_id=8, scope="summary")

    assert cache_service.set(k_stats, {"total": 3}, ttl_seconds=9999) is True
    # TTL must be clamped to max 300s by default
    assert fake.store[k_stats][1] == 300
    assert cache_service.set(k_jobs_a, [{"id": 1}], ttl_seconds=60) is True
    assert cache_service.set(k_jobs_b, [{"id": 1}, {"id": 2}], ttl_seconds=60) is True
    assert cache_service.set(k_other, {"total": 99}, ttl_seconds=60) is True

    assert cache_service.get(k_stats) == {"total": 3}
    assert invalidate_recruiter_dashboard(7) == 3
    assert cache_service.get(k_stats) is None
    assert cache_service.get(k_jobs_a) is None
    assert cache_service.get(k_jobs_b) is None
    # Another user's cache entry MUST remain untouched
    assert cache_service.get(k_other) == {"total": 99}


def test_redis_outage_fails_open_and_redacts_credentials(monkeypatch, caplog):
    from backend.config import settings
    monkeypatch.setenv("REDIS_URL", "redis://admin:TopSecretPW@redis.internal:6379/0")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://admin:TopSecretPW@redis.internal:6379/0")
    monkeypatch.setenv("CACHE_OUTAGE_COOLDOWN_SECONDS", "0")
    fake = _FakeRedis(fail=True)
    cache_service.set_redis_client_for_tests(fake, url="redis://admin:TopSecretPW@redis.internal:6379/0")

    with caplog.at_level(logging.WARNING, logger="resume_screener"):
        assert cache_service.get("any:key") is None
        assert cache_service.set("any:key", {"ok": True}, ttl_seconds=30) is False
        assert cache_service.delete("any:key") == 0

    assert get_cache_stats()["errors"] >= 3
    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "TopSecretPW" not in joined
    assert "supersecret" not in joined


def test_router_caching_and_write_invalidation_on_file_sqlite(tmp_path):
    db_file = tmp_path / "cache_test.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    Base.metadata.create_all(bind=eng)

    db = SessionLocal()
    try:
        cand = User(firebase_uid="fb-cand", email="cand@test.local", role=UserRole.CANDIDATE, profile_completed=True)
        rec = User(firebase_uid="fb-rec", email="rec@test.local", role=UserRole.RECRUITER, profile_completed=True)
        db.add_all([cand, rec])
        db.flush()

        db.add(RecruiterProfile(user_id=rec.id, company_name="Acme", company_type=CompanyType.STARTUP, hiring_domain="Eng"))
        resume = Resume(candidate_id=cand.id, version=1, label="v1", status=ResumeStatus.ACTIVE, extracted_text="Python dev")
        jd = JobDescription(owner_id=rec.id, title="Backend Eng", description="Need Python and SQL", is_archived=False)
        snap = JobDescriptionSnapshot(owner_id=rec.id, title="Backend Eng", description="Need Python and SQL", content_hash="abc")
        profile = ScoringProfile(name="Default SWE", weights={"skills": 0.5, "experience": 0.25, "education": 0.15, "projects": 0.1}, is_default=True)
        db.add_all([resume, jd, snap, profile])
        db.flush()
        snap.job_description_id = jd.id
        db.add(ScanResult(resume_id=resume.id, job_description_id=jd.id, job_description_snapshot_id=snap.id, ats_score=88.0, analysis_metadata={"candidate": {"experience": 4, "education": "Bachelor"}, "skills": {"matched": ["Python"], "missing": ["Docker"]}}))
        db.commit()

        def override_get_db():
            s = SessionLocal()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)

        # Candidate stats miss -> hit -> invalidated on delete
        with patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "fb-cand", "email": "cand@test.local"}):
            hdr = {"Authorization": "Bearer fake"}
            r1 = client.get("/api/candidate/stats", headers=hdr)
            assert r1.status_code == 200 and r1.json()["latest_ats_score"] == 88.0
            assert get_cache_stats()["misses"] == 1
            r2 = client.get("/api/candidate/stats", headers=hdr)
            assert r2.status_code == 200 and r2.json()["latest_ats_score"] == 88.0
            assert get_cache_stats()["hits"] == 1
            assert client.delete(f"/api/candidate/resumes/{resume.id}", headers=hdr).status_code == 200
            r3 = client.get("/api/candidate/stats", headers=hdr)
            assert r3.status_code == 200 and r3.json()["latest_ats_score"] is None

        # Recruiter stats, jobs, profiles cache hit & invalidation on job create
        with patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "fb-rec", "email": "rec@test.local"}):
            hdr = {"Authorization": "Bearer fake"}
            s1 = client.get("/api/recruiter/stats", headers=hdr)
            assert s1.status_code == 200 and s1.json()["total_candidates_screened"] == 1
            s2 = client.get("/api/recruiter/stats", headers=hdr)
            assert s2.status_code == 200 and s2.json()["total_candidates_screened"] == 1

            j1 = client.get("/api/recruiter/jobs", headers=hdr)
            assert j1.status_code == 200 and len(j1.json()) == 1
            hits_before = get_cache_stats()["hits"]
            j2 = client.get("/api/recruiter/jobs", headers=hdr)
            assert j2.status_code == 200 and get_cache_stats()["hits"] == hits_before + 1

            # Create a new JD -> invalidates recruiter_jobs cache immediately
            create_resp = client.post(
                "/api/recruiter/jobs",
                headers=hdr,
                data={"name": "Data Eng", "description": "Need Spark, Airflow, and SQL"},
            )
            assert create_resp.status_code == 200
            j3 = client.get("/api/recruiter/jobs", headers=hdr)
            assert j3.status_code == 200 and len(j3.json()) == 2

            # Profiles cache
            p1 = client.get("/api/recruiter/profiles", headers=hdr)
            assert p1.status_code == 200 and len(p1.json()) == 1
            hits_before_p = get_cache_stats()["hits"]
            p2 = client.get("/api/recruiter/profiles", headers=hdr)
            assert p2.status_code == 200 and get_cache_stats()["hits"] == hits_before_p + 1
    finally:
        app.dependency_overrides.clear()
        db.close()
        eng.dispose()
