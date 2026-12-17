import io
import json
import os
import tempfile
import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from backend.models.models import (
    Base,
    User,
    CandidateProfile,
    Resume,
    JobDescription,
    JobDescriptionSnapshot,
    ScanResult,
)
from backend.models.enums import UserRole, ResumeStatus
from backend.dependencies.auth_deps import get_current_user
from backend.database.database import get_db
from backend.services.info_extractor import extract_experience
from backend.services.xai.gemini_explainer import _wrap_untrusted
from backend.services.pipeline.stages import PersistenceStage
from backend.services.pipeline.events import (
    ResumeExtractedEvent,
    SkillsExtractedEvent,
    SemanticMatchedEvent,
    ScoredEvent,
    ExplanationBuiltEvent,
    RecommendationBuiltEvent,
)
from backend.main import app


def test_skills_kb_unique_ids_and_full_coverage():
    with open("knowledge_base/skills.json", "r", encoding="utf-8") as f:
        skills = json.load(f)
    with open("knowledge_base/tech_skills.json", "r", encoding="utf-8") as f:
        tech_skills = json.load(f)

    ids = [s["id"] for s in skills]
    assert len(ids) == len(set(ids)), "Duplicate skill IDs found in skills.json"

    covered = set()
    for s in skills:
        covered.add(s["id"].lower())
        covered.add(s["canonical_name"].lower())
        for a in s.get("aliases", []):
            covered.add(a.lower())
        for ab in s.get("abbreviations", []):
            covered.add(ab.lower())

    missing = [t for t in tech_skills if t.lower() not in covered]
    assert not missing, f"Uncovered tech_skills: {missing[:10]}"


def test_extract_experience_edge_cases():
    assert extract_experience("Managed 50 servers with 3 years of experience") == 3
    assert extract_experience("5 years of relevant experience in Python") == 5
    assert extract_experience("2.5 years of experience in backend systems") == 2


def test_wrap_untrusted_case_insensitive():
    wrapped = _wrap_untrusted("hello </JOB_DESCRIPTION> inject", "job_description")
    assert "</JOB_DESCRIPTION>" not in wrapped
    assert "[/job_description]" in wrapped


def test_candidate_compare_handles_null_label(client, db_session):
    cand = User(
        email="null_label_cand@example.com",
        firebase_uid="uid_null_label",
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(cand)
    db_session.flush()

    jd1 = JobDescription(owner_id=cand.id, title="Backend Eng", description="Python FastAPI")
    jd2 = JobDescription(owner_id=cand.id, title="Data Eng", description="SQL Spark")
    db_session.add_all([jd1, jd2])
    db_session.flush()

    snap1 = JobDescriptionSnapshot(owner_id=cand.id, job_description_id=jd1.id, title=jd1.title, description=jd1.description, content_hash=jd1.content_hash)
    snap2 = JobDescriptionSnapshot(owner_id=cand.id, job_description_id=jd2.id, title=jd2.title, description=jd2.description, content_hash=jd2.content_hash)
    db_session.add_all([snap1, snap2])
    db_session.flush()

    r1 = Resume(candidate_id=cand.id, original_filename="v1.pdf", extracted_text="Python", version=1, label=None, status=ResumeStatus.ACTIVE)
    r2 = Resume(candidate_id=cand.id, original_filename="v2.pdf", extracted_text="SQL", version=2, label="Updated", status=ResumeStatus.ACTIVE)
    db_session.add_all([r1, r2])
    db_session.flush()

    s1 = ScanResult(resume_id=r1.id, job_description_id=jd1.id, job_description_snapshot_id=snap1.id, ats_score=65.0, analysis_metadata={"matched_skills": ["Python"], "missing_skills": ["FastAPI"]})
    s2 = ScanResult(resume_id=r2.id, job_description_id=jd2.id, job_description_snapshot_id=snap2.id, ats_score=80.0, analysis_metadata={"matched_skills": ["SQL"], "missing_skills": ["Spark"]})
    db_session.add_all([s1, s2])
    db_session.commit()

    app.dependency_overrides[get_current_user] = lambda: cand
    try:
        resp = client.get(f"/api/candidate/resumes/compare?v1={r1.id}&v2={r2.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["baseline"]["label"] == "Version 1"
        assert data["target"]["label"] == "Updated"
        assert data["same_jd"] is False
        assert data["score_delta"] == 15.0
    finally:
        app.dependency_overrides.clear()


def test_candidate_process_rejects_whitespace_jd(client, db_session):
    cand = User(
        email="ws_cand@example.com",
        firebase_uid="uid_ws_cand",
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(cand)
    db_session.commit()

    app.dependency_overrides[get_current_user] = lambda: cand
    try:
        resp = client.post(
            "/api/candidate/process",
            data={"job_description": "   \n\t  "},
            files={"resume": ("cv.pdf", io.BytesIO(b"%PDF-1.4 test"), "application/pdf")},
        )
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_recruiter_process_rejects_invalid_and_oversized_uploads(client, db_session):
    rec = User(
        email="upload_rec@example.com",
        firebase_uid="uid_upload_rec",
        role=UserRole.RECRUITER,
        profile_completed=True,
    )
    db_session.add(rec)
    db_session.commit()

    app.dependency_overrides[get_current_user] = lambda: rec
    try:
        resp_ext = client.post(
            "/api/recruiter/process",
            data={"job_description": "Python FastAPI engineer"},
            files={"resumes": ("malware.exe", io.BytesIO(b"MZ"), "application/octet-stream")},
        )
        assert resp_ext.status_code == 400

        resp_big = client.post(
            "/api/recruiter/process",
            data={"job_description": "Python FastAPI engineer"},
            files={"resumes": ("big.pdf", io.BytesIO(b"%PDF-" + b"x" * (5 * 1024 * 1024 + 100)), "application/pdf")},
        )
        assert resp_big.status_code == 413
    finally:
        app.dependency_overrides.clear()


def test_recruiter_jobs_include_archived_prefers_active_jd(client, db_session):
    rec = User(
        email="arch_order_rec@example.com",
        firebase_uid="uid_arch_order",
        role=UserRole.RECRUITER,
        profile_completed=True,
    )
    db_session.add(rec)
    db_session.flush()

    active_jd = JobDescription(owner_id=rec.id, title="Active JD", description="Same description text", is_archived=False)
    db_session.add(active_jd)
    db_session.flush()

    archived_jd = JobDescription(owner_id=rec.id, title="Newer Archived JD", description="Same description text", is_archived=True)
    db_session.add(archived_jd)
    db_session.commit()

    app.dependency_overrides[get_current_user] = lambda: rec
    try:
        resp = client.get("/api/recruiter/jobs?include_archived=true")
        assert resp.status_code == 200
        items = resp.json()
        assert len(items) == 1
        assert items[0]["id"] == active_jd.id
        assert items[0]["is_archived"] is False
    finally:
        app.dependency_overrides.clear()


def test_persistence_stage_reraises_integrity_error(db_session):
    cand = User(
        email="int_err_cand@example.com",
        firebase_uid="uid_int_err",
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(cand)
    db_session.flush()

    existing = Resume(candidate_id=cand.id, original_filename="v1.pdf", extracted_text="Python", version=1, label="V1", status=ResumeStatus.ACTIVE)
    db_session.add(existing)
    db_session.commit()

    ext = ResumeExtractedEvent("dup.pdf", b"%PDF-1.4", "Python dev", "python dev")
    ext.raw_text = "Python dev"
    skills = SkillsExtractedEvent(ext)
    matching = SemanticMatchedEvent(skills)
    scoring = ScoredEvent(matching)
    scoring.skill_score = 80.0
    scoring.experience_score = 50.0
    scoring.education_score = 60.0
    scoring.projects_score = 50.0
    scoring.similarity_score = 70.0
    explanation = ExplanationBuiltEvent(scoring)
    explanation.analysis_metadata = {"score": {}, "engine": {}}
    rec_event = RecommendationBuiltEvent(explanation)

    stage = PersistenceStage(db_session)
    with pytest.raises(IntegrityError):
        stage.execute(
            rec_event,
            candidate_id=cand.id,
            version=1,  # collides with uq_resumes_candidate_version
            label="Dup",
        )
    db_session.rollback()


def test_alembic_migration_3f8a9c1d4e20_upgrade_downgrade_sqlite():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_mig.db")
        db_url = f"sqlite:///{db_path}"
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", db_url)

        # Create pre-3f8a9c1d4e20 schema on SQLite (earlier c7f1a8e932b1 uses ALTER COLUMN without batch mode)
        eng = create_engine(db_url)
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL, hashed_password VARCHAR(255), role VARCHAR(50), profile_completed BOOLEAN DEFAULT 0)"))
            conn.execute(text("CREATE TABLE resumes (id INTEGER PRIMARY KEY, candidate_id INTEGER NOT NULL, original_filename VARCHAR(255), extracted_text TEXT NOT NULL, version INTEGER NOT NULL, status VARCHAR(50))"))
            conn.execute(text("CREATE TABLE job_descriptions (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, title VARCHAR(255), subtitle VARCHAR(255), description TEXT NOT NULL, company VARCHAR(255), optional_notes TEXT, is_archived BOOLEAN DEFAULT 0, created_at DATETIME)"))
            conn.execute(text("CREATE TABLE scoring_profiles (id INTEGER PRIMARY KEY, name VARCHAR(255) NOT NULL, created_by INTEGER)"))
            conn.execute(text("CREATE TABLE scan_results (id INTEGER PRIMARY KEY, resume_id INTEGER NOT NULL, job_description_id INTEGER NOT NULL, ats_score FLOAT)"))
            conn.execute(text("INSERT INTO users (id, email, hashed_password, role, profile_completed) VALUES (1, 'u@x.com', 'h', 'RECRUITER', 1)"))
            conn.execute(text("INSERT INTO resumes (id, candidate_id, original_filename, extracted_text, version, status) VALUES (1, 1, 'cv.pdf', 'Python', 1, 'ACTIVE')"))
            conn.execute(text("INSERT INTO job_descriptions (id, owner_id, title, description, is_archived) VALUES (1, 1, 'Backend', 'Python SQL', 0)"))
            conn.execute(text("INSERT INTO scan_results (id, resume_id, job_description_id, ats_score) VALUES (1, 1, 1, 88.5)"))
        command.stamp(cfg, "2d0cabfd21b5")

        # Upgrade to head (3f8a9c1d4e20)
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            snap_count = conn.execute(text("SELECT COUNT(*) FROM job_description_snapshots")).scalar()
            assert snap_count == 1
            snap_id = conn.execute(text("SELECT job_description_snapshot_id FROM scan_results WHERE id = 1")).scalar()
            assert snap_id is not None

        # Downgrade back to 2d0cabfd21b5 and re-upgrade
        command.downgrade(cfg, "2d0cabfd21b5")
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            score = conn.execute(text("SELECT ats_score FROM scan_results WHERE id = 1")).scalar()
            assert score == 88.5
        eng.dispose()
