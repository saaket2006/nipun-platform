"""Reproducible synthetic benchmark for Nipun Wave 2A (Phase 6).

Measures:
- Exact SQL query counts and latency (uncached vs cached warm) on dashboard endpoints
- Scalar fetch vs full ORM row transfer for candidate resume uploaded_at
- Concurrent read burst throughput + SQLAlchemy pool statistics
- Optional Neon cold vs warm breakdown when --database-url or NEON_TEST_DATABASE_URL is passed

Safety guardrails:
- NEVER runs against production DATABASE_URL.
- Makes ZERO live paid AI/LLM calls.
- Uses synthetic data only.

Usage:
    python scripts/benchmark_wave2a.py
    python scripts/benchmark_wave2a.py --runs 30 --concurrency 8
    python scripts/benchmark_wave2a.py --database-url "$NEON_TEST_DATABASE_URL" --runs 10
    python scripts/benchmark_wave2a.py --redis-url "redis://localhost:6379/0"
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

# Ensure repo root is importable
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def _summarize(latencies_ms: List[float], query_counts: List[int]) -> Dict[str, Any]:
    return {
        "runs": len(latencies_ms),
        "avg_ms": round(statistics.mean(latencies_ms), 3) if latencies_ms else 0.0,
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
        "avg_queries": round(statistics.mean(query_counts), 2) if query_counts else 0.0,
        "total_queries": sum(query_counts),
    }


def _safety_check_db_url(target_url: str) -> None:
    prod_url = (os.getenv("DATABASE_URL") or "").strip()
    if prod_url and target_url.strip() == prod_url and not target_url.startswith("sqlite:"):
        raise SystemExit(
            "REFUSING TO RUN: target database URL matches DATABASE_URL. "
            "Use an isolated test DB (e.g. NEON_TEST_DATABASE_URL) or local SQLite."
        )


def _seed_synthetic_data(SessionLocal, *, scan_count: int = 200, jd_count: int = 25) -> Dict[str, Any]:
    from backend.models.enums import CompanyType, ResumeStatus, UserRole
    from backend.models.models import (
        CandidateProfile,
        JobDescription,
        JobDescriptionSnapshot,
        RecruiterProfile,
        Resume,
        ScanResult,
        ScoringProfile,
        User,
        compute_jd_content_hash,
    )

    db = SessionLocal()
    try:
        rec = User(firebase_uid="bench-rec", email="bench-rec@example.invalid", role=UserRole.RECRUITER, profile_completed=True)
        cand = User(firebase_uid="bench-cand", email="bench-cand@example.invalid", role=UserRole.CANDIDATE, profile_completed=True)
        db.add_all([rec, cand])
        db.flush()
        db.add(RecruiterProfile(user_id=rec.id, company_name="BenchCo", company_type=CompanyType.STARTUP, hiring_domain="Engineering"))
        db.add(CandidateProfile(user_id=cand.id, current_status="Employed", field_of_study="CS", current_domain="Backend"))

        db.add(
            ScoringProfile(
                name="Benchmark SWE Profile",
                description="Synthetic benchmark profile",
                target_role="Software Engineer",
                weights={"skills": 0.50, "experience": 0.25, "education": 0.15, "projects": 0.10},
                is_default=True,
            )
        )

        jds = []
        snaps = []
        for i in range(jd_count):
            desc = f"Synthetic Job Description #{i}: Python, FastAPI, PostgreSQL, Docker, Kubernetes, Redis."
            jd = JobDescription(
                owner_id=rec.id,
                title=f"Software Engineer #{i}",
                description=desc,
                content_hash=compute_jd_content_hash(desc),
                is_archived=(i % 5 == 0),
            )
            jds.append(jd)
        db.add_all(jds)
        db.flush()

        for jd in jds:
            snaps.append(
                JobDescriptionSnapshot(
                    job_description_id=jd.id,
                    owner_id=rec.id,
                    title=jd.title,
                    description=jd.description,
                    content_hash=jd.content_hash,
                )
            )
        db.add_all(snaps)
        db.flush()

        # Candidate resume with realistic extracted_text payload (~8 KB)
        big_text = ("Python FastAPI PostgreSQL Docker Kubernetes distributed systems experience. " * 110)[:8192]
        cand_resume = Resume(
            candidate_id=cand.id,
            version=1,
            label="Bench v1",
            status=ResumeStatus.ACTIVE,
            original_filename="bench_cv.pdf",
            extracted_text=big_text,
        )
        db.add(cand_resume)
        db.flush()
        db.add(
            ScanResult(
                resume_id=cand_resume.id,
                job_description_id=jds[0].id,
                job_description_snapshot_id=snaps[0].id,
                ats_score=84.5,
                analysis_metadata={
                    "candidate": {"experience": 5, "education": "Bachelor"},
                    "skills": {"matched": ["Python", "FastAPI", "PostgreSQL"], "missing": ["Kubernetes"]},
                },
            )
        )

        # Bulk recruiter resumes & scan results
        resumes = []
        for i in range(scan_count):
            resumes.append(
                Resume(
                    candidate_id=None,
                    version=1,
                    status=ResumeStatus.ACTIVE,
                    original_filename=f"syn_{i}.pdf",
                    extracted_text=f"Synthetic resume {i} " + ("x" * 2048),
                )
            )
        db.add_all(resumes)
        db.flush()

        scans = []
        for i, res in enumerate(resumes):
            jd = jds[i % len(jds)]
            snap = snaps[i % len(snaps)]
            scans.append(
                ScanResult(
                    resume_id=res.id,
                    job_description_id=jd.id,
                    job_description_snapshot_id=snap.id,
                    ats_score=55.0 + (i % 45),
                    analysis_metadata={
                        "candidate": {"experience": 1 + (i % 10), "education": ["Bachelor", "Master", "PhD"][i % 3]},
                        "skills": {
                            "matched": ["Python", "SQL", "Docker"][: (i % 3) + 1],
                            "missing": ["Kubernetes", "Redis", "Terraform"][: (i % 2) + 1],
                        },
                    },
                )
            )
        db.add_all(scans)
        db.commit()
        return {"rec_id": rec.id, "cand_id": cand.id, "cand_resume_id": cand_resume.id, "scan_count": scan_count, "jd_count": jd_count}
    finally:
        db.close()


def _pool_snapshot(engine) -> Dict[str, Any]:
    pool = engine.pool
    info: Dict[str, Any] = {"pool_class": type(pool).__name__}
    for attr in ("size", "checkedin", "checkedout", "overflow"):
        fn = getattr(pool, attr, None)
        if callable(fn):
            try:
                info[attr] = fn()
            except Exception:
                pass
    return info


def run_benchmark(*, db_url: str, redis_url: str, runs: int, concurrency: int, scan_count: int) -> Dict[str, Any]:
    _safety_check_db_url(db_url)
    os.environ["DEBUG"] = "True"
    os.environ["JWT_SECRET"] = os.getenv("JWT_SECRET") or "bench-secret-not-for-prod"
    if not db_url.startswith("sqlite:"):
        os.environ["DATABASE_URL"] = db_url
    else:
        os.environ.pop("DATABASE_URL", None)
    if redis_url:
        os.environ["REDIS_URL"] = redis_url

    from fastapi.testclient import TestClient
    from backend.database.database import Base, get_db
    from backend.main import app
    from backend.models.models import Resume
    from backend.services.cache import cache_service, get_cache_stats

    cache_service.reset_for_tests()
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite:") else {}
    cold_start_t0 = time.perf_counter()
    engine = create_engine(db_url, connect_args=connect_args, pool_pre_ping=True)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    cold_connect_ms = round((time.perf_counter() - cold_start_t0) * 1000, 3)

    warm_t0 = time.perf_counter()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    warm_ping_ms = round((time.perf_counter() - warm_t0) * 1000, 3)

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    seeded = _seed_synthetic_data(SessionLocal, scan_count=scan_count, jd_count=25)

    query_counter = {"count": 0}

    @event.listens_for(engine, "before_cursor_execute")
    def _count_sql(*_args, **_kwargs):
        query_counter["count"] += 1

    def override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    def _measure_endpoint(path: str, uid: str, email: str, *, cache_enabled: bool) -> Dict[str, Any]:
        os.environ["CACHE_ENABLED"] = "True" if cache_enabled else "False"
        cache_service.reset_for_tests()
        latencies: List[float] = []
        queries: List[int] = []
        with patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": uid, "email": email}):
            hdr = {"Authorization": "Bearer bench"}
            for _ in range(runs):
                query_counter["count"] = 0
                t0 = time.perf_counter()
                resp = client.get(path, headers=hdr)
                elapsed = (time.perf_counter() - t0) * 1000
                if resp.status_code != 200:
                    raise RuntimeError(f"Benchmark endpoint {path} returned {resp.status_code}")
                latencies.append(elapsed)
                queries.append(query_counter["count"])
        summary = _summarize(latencies, queries)
        summary["cache_stats"] = get_cache_stats()
        return summary

    endpoints = [
        ("recruiter_stats", "/api/recruiter/stats", "bench-rec", "bench-rec@example.invalid"),
        ("recruiter_jobs", "/api/recruiter/jobs", "bench-rec", "bench-rec@example.invalid"),
        ("recruiter_profiles", "/api/recruiter/profiles", "bench-rec", "bench-rec@example.invalid"),
        ("candidate_stats", "/api/candidate/stats", "bench-cand", "bench-cand@example.invalid"),
    ]

    try:
        results: Dict[str, Any] = {
            "dialect": engine.dialect.name,
            "redis_configured": bool(redis_url),
            "seeded": seeded,
            "connection": {"cold_connect_plus_ping_ms": cold_connect_ms, "warm_ping_ms": warm_ping_ms},
            "endpoints": {},
        }

        for name, path, uid, email in endpoints:
            before = _measure_endpoint(path, uid, email, cache_enabled=False)
            after = _measure_endpoint(path, uid, email, cache_enabled=True)
            q_delta_pct = (
                round(((before["avg_queries"] - after["avg_queries"]) / before["avg_queries"]) * 100, 1)
                if before["avg_queries"] > 0
                else 0.0
            )
            l_delta_pct = (
                round(((before["avg_ms"] - after["avg_ms"]) / before["avg_ms"]) * 100, 1)
                if before["avg_ms"] > 0
                else 0.0
            )
            results["endpoints"][name] = {
                "before_uncached": before,
                "after_cached": after,
                "query_reduction_pct": q_delta_pct,
                "latency_reduction_pct": l_delta_pct,
            }

        # Scalar uploaded_at vs full Resume ORM fetch
        full_lat, scalar_lat = [], []
        full_bytes, scalar_bytes = 0, 0
        for _ in range(runs):
            db = SessionLocal()
            t0 = time.perf_counter()
            row = db.query(Resume).filter(Resume.id == seeded["cand_resume_id"]).first()
            full_lat.append((time.perf_counter() - t0) * 1000)
            full_bytes = len((row.extracted_text or "").encode("utf-8")) if row else 0
            db.close()

            db = SessionLocal()
            t0 = time.perf_counter()
            dt = db.query(Resume.uploaded_at).filter(Resume.id == seeded["cand_resume_id"]).scalar()
            scalar_lat.append((time.perf_counter() - t0) * 1000)
            scalar_bytes = len(dt.isoformat().encode("utf-8")) if dt else 0
            db.close()

        results["candidate_uploaded_at_fetch"] = {
            "before_full_orm_avg_ms": round(statistics.mean(full_lat), 3),
            "before_extracted_text_bytes": full_bytes,
            "after_scalar_avg_ms": round(statistics.mean(scalar_lat), 3),
            "after_scalar_bytes": scalar_bytes,
        }

        # Concurrent cached read burst
        os.environ["CACHE_ENABLED"] = "True"
        cache_service.reset_for_tests()
        query_counter["count"] = 0
        with patch("backend.dependencies.auth_deps.verify_firebase_id_token", return_value={"uid": "bench-rec", "email": "bench-rec@example.invalid"}):
            hdr = {"Authorization": "Bearer bench"}
            # Warm cache once
            client.get("/api/recruiter/stats", headers=hdr)
            warm_queries_before = query_counter["count"]

            def _hit(_idx):
                t0 = time.perf_counter()
                r = client.get("/api/recruiter/stats", headers=hdr)
                return (time.perf_counter() - t0) * 1000, r.status_code

            burst_n = max(concurrency * 2, 16)
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                outcomes = list(pool.map(_hit, range(burst_n)))
            burst_lat = [lat for lat, _ in outcomes]
            burst_ok = sum(1 for _, code in outcomes if code == 200)
            burst_queries = query_counter["count"] - warm_queries_before

        results["concurrent_burst"] = {
            "requests": burst_n,
            "concurrency": concurrency,
            "ok_count": burst_ok,
            "avg_ms": round(statistics.mean(burst_lat), 3),
            "p95_ms": _percentile(burst_lat, 95),
            "db_queries_during_burst": burst_queries,
            "cache_stats": get_cache_stats(),
            "pool_stats": _pool_snapshot(engine),
        }
        return results
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Nipun Wave 2A synthetic performance benchmark")
    parser.add_argument("--database-url", default="", help="Optional isolated test DB URL (defaults to temp SQLite file)")
    parser.add_argument("--redis-url", default=os.getenv("REDIS_URL", ""), help="Optional Redis URL")
    parser.add_argument("--runs", type=int, default=25, help="Requests per endpoint mode")
    parser.add_argument("--concurrency", type=int, default=8, help="Worker threads for burst test")
    parser.add_argument("--scans", type=int, default=200, help="Synthetic ScanResult rows to seed")
    args = parser.parse_args()

    tmp_dir = None
    db_url = args.database_url.strip() or (os.getenv("NEON_TEST_DATABASE_URL") or "").strip()
    if not db_url:
        tmp_dir = tempfile.TemporaryDirectory(prefix="nipun_bench_")
        db_url = f"sqlite:///{Path(tmp_dir.name) / 'bench.db'}"

    try:
        report = run_benchmark(
            db_url=db_url,
            redis_url=args.redis_url.strip(),
            runs=max(3, args.runs),
            concurrency=max(2, args.concurrency),
            scan_count=max(20, args.scans),
        )
        print(json.dumps(report, indent=2))
    finally:
        if tmp_dir is not None:
            tmp_dir.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
