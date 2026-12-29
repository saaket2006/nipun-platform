"""
Focused security test suite for Authentication, RBAC, IDOR/BOLA, and privilege-escalation boundaries.

Covers:
1. Missing, malformed, expired, revoked, missing-UID, and provider-unavailable tokens.
2. Cross-role access enforcement (candidate -> recruiter, recruiter -> candidate, unassigned -> both).
3. Same-role cross-user IDOR/BOLA (read, list, update, delete, nested resources) for resumes,
   job descriptions, screening history/results, stats, and profiles, verifying rejected operations
   do not mutate database state.
4. Client-supplied role, ownership, and identity spoofing fields.
"""

from contextlib import contextmanager
import datetime
from io import BytesIO
from unittest.mock import patch

import pytest
from firebase_admin import auth as firebase_auth

from backend.limiter import limiter
from backend.models.enums import CompanyType, ResumeStatus, UserRole
from backend.models.models import (
    CandidateProfile,
    JobDescription,
    JobDescriptionSnapshot,
    RecruiterProfile,
    Resume,
    ScanResult,
    ScreeningTask,
    User,
    compute_jd_content_hash,
)


@pytest.fixture(autouse=True)
def disable_rate_limiting():
    """Temporarily disables SlowAPI rate limiting for deterministic security tests."""
    limiter.enabled = False
    yield
    limiter.enabled = True


@contextmanager
def mock_firebase_user(user: User):
    """Mocks Firebase token verification to resolve to the given User's firebase_uid."""
    with patch("backend.dependencies.auth_deps.verify_firebase_id_token") as mock_verify:
        mock_verify.return_value = {
            "uid": user.firebase_uid,
            "email": user.email,
            "email_verified": True,
        }
        yield mock_verify


def auth_headers(token: str = "valid-test-token") -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def isolated_actors(db_session):
    """Creates isolated Candidate A/B, Recruiter A/B, and Unassigned users with profiles."""
    cand_a = User(
        firebase_uid="uid_cand_a",
        email="cand_a@example.com",
        role=UserRole.CANDIDATE,
        profile_completed=True,
        display_name="Candidate A",
    )
    cand_b = User(
        firebase_uid="uid_cand_b",
        email="cand_b@example.com",
        role=UserRole.CANDIDATE,
        profile_completed=True,
        display_name="Candidate B",
    )
    rec_a = User(
        firebase_uid="uid_rec_a",
        email="rec_a@example.com",
        role=UserRole.RECRUITER,
        profile_completed=True,
        display_name="Recruiter A",
    )
    rec_b = User(
        firebase_uid="uid_rec_b",
        email="rec_b@example.com",
        role=UserRole.RECRUITER,
        profile_completed=True,
        display_name="Recruiter B",
    )
    unassigned = User(
        firebase_uid="uid_unassigned",
        email="unassigned@example.com",
        role=UserRole.UNASSIGNED,
        profile_completed=False,
        display_name="Unassigned User",
    )
    db_session.add_all([cand_a, cand_b, rec_a, rec_b, unassigned])
    db_session.commit()
    for u in (cand_a, cand_b, rec_a, rec_b, unassigned):
        db_session.refresh(u)

    db_session.add_all([
        CandidateProfile(
            user_id=cand_a.id,
            current_status="Student",
            field_of_study="Computer Science",
            current_domain="Backend",
            resume_version_counter=2,
        ),
        CandidateProfile(
            user_id=cand_b.id,
            current_status="Professional",
            field_of_study="Data Science",
            current_domain="ML",
            resume_version_counter=1,
        ),
        RecruiterProfile(
            user_id=rec_a.id,
            company_name="Alpha Corp",
            company_type=CompanyType.STARTUP,
            hiring_domain="Engineering",
        ),
        RecruiterProfile(
            user_id=rec_b.id,
            company_name="Beta Corp",
            company_type=CompanyType.ENTERPRISE,
            hiring_domain="Product",
        ),
    ])
    db_session.commit()

    return {
        "cand_a": cand_a,
        "cand_b": cand_b,
        "rec_a": rec_a,
        "rec_b": rec_b,
        "unassigned": unassigned,
    }


@pytest.fixture
def isolated_resources(db_session, isolated_actors):
    """Seeds isolated resumes, JDs, snapshots, scan results, and screening tasks per owner."""
    cand_a = isolated_actors["cand_a"]
    cand_b = isolated_actors["cand_b"]
    rec_a = isolated_actors["rec_a"]
    rec_b = isolated_actors["rec_b"]

    # Candidate A JDs & Resumes (2 versions)
    jd_ca_text = "Senior Python Backend Engineer with FastAPI and PostgreSQL"
    jd_ca = JobDescription(
        owner_id=cand_a.id,
        title="Cand A JD",
        description=jd_ca_text,
        content_hash=compute_jd_content_hash(jd_ca_text),
    )
    jd_cb_text = "Data Scientist with PyTorch and SQL"
    jd_cb = JobDescription(
        owner_id=cand_b.id,
        title="Cand B JD",
        description=jd_cb_text,
        content_hash=compute_jd_content_hash(jd_cb_text),
    )

    # Recruiter A & B JDs (active + archived for Recruiter A)
    jd_ra_text = "Recruiter A Active JD: Cloud Architect AWS Kubernetes"
    jd_ra_active = JobDescription(
        owner_id=rec_a.id,
        title="Rec A Active JD",
        description=jd_ra_text,
        content_hash=compute_jd_content_hash(jd_ra_text),
        is_archived=False,
    )
    jd_ra_arch_text = "Recruiter A Archived JD: Staff SRE Terraform"
    jd_ra_archived = JobDescription(
        owner_id=rec_a.id,
        title="Rec A Archived JD",
        description=jd_ra_arch_text,
        content_hash=compute_jd_content_hash(jd_ra_arch_text),
        is_archived=True,
    )
    jd_rb_text = "Recruiter B Active JD: Frontend React TypeScript"
    jd_rb_active = JobDescription(
        owner_id=rec_b.id,
        title="Rec B Active JD",
        description=jd_rb_text,
        content_hash=compute_jd_content_hash(jd_rb_text),
        is_archived=False,
    )

    db_session.add_all([jd_ca, jd_cb, jd_ra_active, jd_ra_archived, jd_rb_active])
    db_session.flush()

    # Snapshots
    snap_ca = JobDescriptionSnapshot(
        job_description_id=jd_ca.id,
        owner_id=cand_a.id,
        title=jd_ca.title,
        description=jd_ca.description,
        content_hash=jd_ca.content_hash,
    )
    snap_cb = JobDescriptionSnapshot(
        job_description_id=jd_cb.id,
        owner_id=cand_b.id,
        title=jd_cb.title,
        description=jd_cb.description,
        content_hash=jd_cb.content_hash,
    )
    snap_ra = JobDescriptionSnapshot(
        job_description_id=jd_ra_active.id,
        owner_id=rec_a.id,
        title=jd_ra_active.title,
        description=jd_ra_active.description,
        content_hash=jd_ra_active.content_hash,
    )
    snap_rb = JobDescriptionSnapshot(
        job_description_id=jd_rb_active.id,
        owner_id=rec_b.id,
        title=jd_rb_active.title,
        description=jd_rb_active.description,
        content_hash=jd_rb_active.content_hash,
    )
    db_session.add_all([snap_ca, snap_cb, snap_ra, snap_rb])
    db_session.flush()

    # Resumes
    res_ca_1 = Resume(
        candidate_id=cand_a.id,
        version=1,
        label="Cand A v1",
        label_source="USER",
        status=ResumeStatus.ACTIVE,
        extracted_text="Candidate A Resume v1 Python FastAPI",
        original_filename="cand_a_v1.pdf",
        file_type="pdf",
    )
    res_ca_2 = Resume(
        candidate_id=cand_a.id,
        version=2,
        label="Cand A v2",
        label_source="USER",
        status=ResumeStatus.ACTIVE,
        extracted_text="Candidate A Resume v2 Python FastAPI Docker",
        original_filename="cand_a_v2.pdf",
        file_type="pdf",
    )
    res_cb_1 = Resume(
        candidate_id=cand_b.id,
        version=1,
        label="Cand B v1",
        label_source="USER",
        status=ResumeStatus.ACTIVE,
        extracted_text="Candidate B Resume v1 PyTorch SQL",
        original_filename="cand_b_v1.pdf",
        file_type="pdf",
    )
    res_ra_upload = Resume(
        candidate_id=None,
        version=1,
        label=None,
        status=ResumeStatus.ACTIVE,
        extracted_text="Applicant for Recruiter A",
        original_filename="applicant_a.pdf",
        file_type="pdf",
    )
    res_rb_upload = Resume(
        candidate_id=None,
        version=1,
        label=None,
        status=ResumeStatus.ACTIVE,
        extracted_text="Applicant for Recruiter B",
        original_filename="applicant_b.pdf",
        file_type="pdf",
    )
    db_session.add_all([res_ca_1, res_ca_2, res_cb_1, res_ra_upload, res_rb_upload])
    db_session.flush()

    # Scan results (with nested recommendations on Candidate A's resume)
    scan_ca_1 = ScanResult(
        resume_id=res_ca_1.id,
        job_description_id=jd_ca.id,
        job_description_snapshot_id=snap_ca.id,
        ats_score=88.5,
        analysis_metadata={
            "skills": {"extracted": ["Python"], "matched": ["Python"], "missing": ["Docker"]},
            "recommendations": {
                "list": [
                    {
                        "id": "rec-1",
                        "title": "Add Docker",
                        "status": "ACTIVE",
                        "accepted_by_user": False,
                    }
                ]
            },
        },
    )
    scan_ca_2 = ScanResult(
        resume_id=res_ca_2.id,
        job_description_id=jd_ca.id,
        job_description_snapshot_id=snap_ca.id,
        ats_score=91.0,
        analysis_metadata={
            "skills": {"extracted": ["Python", "Docker"], "matched": ["Python", "Docker"], "missing": []},
        },
    )
    scan_cb_1 = ScanResult(
        resume_id=res_cb_1.id,
        job_description_id=jd_cb.id,
        job_description_snapshot_id=snap_cb.id,
        ats_score=64.0,
        analysis_metadata={
            "skills": {"extracted": ["SQL"], "matched": ["SQL"], "missing": ["PyTorch"]},
        },
    )
    scan_ra = ScanResult(
        resume_id=res_ra_upload.id,
        job_description_id=jd_ra_active.id,
        job_description_snapshot_id=snap_ra.id,
        ats_score=92.0,
        analysis_metadata={"candidate": {"experience": 5, "education": "Masters"}, "skills": {"matched": ["AWS"], "missing": []}},
    )
    scan_rb = ScanResult(
        resume_id=res_rb_upload.id,
        job_description_id=jd_rb_active.id,
        job_description_snapshot_id=snap_rb.id,
        ats_score=55.0,
        analysis_metadata={"candidate": {"experience": 2, "education": "Bachelors"}, "skills": {"matched": ["React"], "missing": ["TypeScript"]}},
    )
    db_session.add_all([scan_ca_1, scan_ca_2, scan_cb_1, scan_ra, scan_rb])

    # Screening tasks
    task_ra = ScreeningTask(
        recruiter_id=rec_a.id,
        role="Rec A Cloud Architect",
        job_description=jd_ra_text,
        resume_count=1,
        ranked_results=[{"name": "Secret Applicant A", "similarity_score": 92.0}],
        created_at=datetime.datetime.utcnow(),
    )
    task_rb = ScreeningTask(
        recruiter_id=rec_b.id,
        role="Rec B Frontend Dev",
        job_description=jd_rb_text,
        resume_count=1,
        ranked_results=[{"name": "Secret Applicant B", "similarity_score": 55.0}],
        created_at=datetime.datetime.utcnow(),
    )
    db_session.add_all([task_ra, task_rb])
    db_session.commit()

    for obj in (
        jd_ca, jd_cb, jd_ra_active, jd_ra_archived, jd_rb_active,
        res_ca_1, res_ca_2, res_cb_1, scan_ca_1, task_ra, task_rb,
    ):
        db_session.refresh(obj)

    return {
        "jd_ra_active": jd_ra_active,
        "jd_ra_archived": jd_ra_archived,
        "jd_rb_active": jd_rb_active,
        "res_ca_1": res_ca_1,
        "res_ca_2": res_ca_2,
        "res_cb_1": res_cb_1,
        "scan_ca_1": scan_ca_1,
        "task_ra": task_ra,
        "task_rb": task_rb,
    }


# ==============================================================================
# 1. TOKEN & AUTHENTICATION BOUNDARY TESTS
# ==============================================================================

@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/auth/me"),
        ("GET", "/api/profile"),
        ("GET", "/api/onboarding/status"),
        ("POST", "/api/onboarding"),
        ("GET", "/api/candidate/resumes"),
        ("GET", "/api/candidate/stats"),
        ("GET", "/api/recruiter/jobs"),
        ("GET", "/api/recruiter/history"),
        ("GET", "/api/recruiter/stats"),
        ("GET", "/api/recruiter/profiles"),
    ],
)
def test_missing_token_rejected_with_401(client, method, path):
    """Unauthenticated requests without Authorization header must return 401."""
    resp = client.request(method, path)
    assert resp.status_code == 401


@pytest.mark.parametrize(
    "header_value",
    [
        "NotBearer abc",
        "Bearer",
        "Bearer ",
        "Token xyz",
    ],
)
def test_malformed_authorization_header_rejected_with_401(client, header_value):
    """Malformed Authorization headers must be rejected with 401."""
    with patch("backend.core.firebase.get_firebase_admin_app", return_value=object()), patch(
        "backend.core.firebase.auth.verify_id_token",
        side_effect=firebase_auth.InvalidIdTokenError("bad token"),
    ):
        resp = client.get("/api/auth/me", headers={"Authorization": header_value})
        assert resp.status_code == 401


@pytest.mark.parametrize(
    "exc",
    [
        firebase_auth.ExpiredIdTokenError("expired", cause=None),
        firebase_auth.RevokedIdTokenError("revoked"),
        firebase_auth.InvalidIdTokenError("invalid"),
        RuntimeError("unexpected provider error"),
    ],
)
def test_invalid_expired_revoked_tokens_rejected_with_401(client, exc):
    """Expired, revoked, invalid, or unexpectedly failing Firebase tokens must return 401."""
    with patch("backend.core.firebase.get_firebase_admin_app", return_value=object()), patch(
        "backend.core.firebase.auth.verify_id_token", side_effect=exc
    ):
        resp = client.get("/api/profile", headers=auth_headers("bad-token"))
        assert resp.status_code == 401


def test_token_missing_uid_claim_rejected_with_401(client):
    """A verified token payload lacking a 'uid' claim must return 401."""
    with patch("backend.dependencies.auth_deps.verify_firebase_id_token") as mock_verify:
        mock_verify.return_value = {"email": "nouid@example.com", "email_verified": True}
        resp = client.get("/api/auth/me", headers=auth_headers("no-uid"))
        assert resp.status_code == 401


def test_auth_provider_unavailable_returns_503(client):
    """When Firebase Admin SDK is uninitialized, protected endpoints fail closed with 503."""
    with patch("backend.core.firebase.get_firebase_admin_app", return_value=None):
        resp = client.get("/api/auth/me", headers=auth_headers("any-token"))
        assert resp.status_code == 503
        assert "unavailable" in resp.json()["detail"].lower()


# ==============================================================================
# 2. CROSS-ROLE RBAC ENFORCEMENT TESTS
# ==============================================================================

def test_candidate_blocked_from_all_recruiter_endpoints(client, db_session, isolated_actors, isolated_resources):
    """A Candidate must receive 403 on every recruiter endpoint and mutate zero DB state."""
    cand_a = isolated_actors["cand_a"]
    rec_a = isolated_actors["rec_a"]
    jd_ra = isolated_resources["jd_ra_active"]
    jd_ra_arch = isolated_resources["jd_ra_archived"]
    task_ra = isolated_resources["task_ra"]

    initial_jd_count = db_session.query(JobDescription).count()
    initial_jd_title = jd_ra.title

    with mock_firebase_user(cand_a):
        assert client.get("/api/recruiter/jobs", headers=auth_headers()).status_code == 403
        assert client.post(
            "/api/recruiter/jobs",
            headers=auth_headers(),
            data={"title": "Hijack", "description": "Hijack JD"},
        ).status_code == 403
        assert client.put(
            f"/api/recruiter/jobs/{jd_ra.id}",
            headers=auth_headers(),
            data={"title": "Tampered", "description": "Tampered JD"},
        ).status_code == 403
        assert client.post(f"/api/recruiter/jobs/{jd_ra_arch.id}/restore", headers=auth_headers()).status_code == 403
        assert client.delete(f"/api/recruiter/jobs/{jd_ra.id}", headers=auth_headers()).status_code == 403
        assert client.delete(f"/api/recruiter/jobs/{jd_ra.id}/delete", headers=auth_headers()).status_code == 403
        assert client.get("/api/recruiter/history", headers=auth_headers()).status_code == 403
        assert client.get(f"/api/recruiter/history/{task_ra.id}", headers=auth_headers()).status_code == 403
        assert client.get("/api/recruiter/stats", headers=auth_headers()).status_code == 403
        assert client.get("/api/recruiter/profiles", headers=auth_headers()).status_code == 403
        assert client.patch(
            "/api/recruiter/profile",
            headers=auth_headers(),
            json={"company_name": "Evil Corp"},
        ).status_code == 403
        assert client.post(
            "/api/recruiter/process",
            headers=auth_headers(),
            data={"job_description": "Test JD"},
            files={"resumes": ("test.pdf", BytesIO(b"%PDF-1.4 test"), "application/pdf")},
        ).status_code == 403
        assert client.post(
            "/api/process",
            headers=auth_headers(),
            data={"job_description": "Test JD"},
            files={"resumes": ("test.pdf", BytesIO(b"%PDF-1.4 test"), "application/pdf")},
        ).status_code == 403

    db_session.refresh(jd_ra)
    db_session.refresh(rec_a)
    assert db_session.query(JobDescription).count() == initial_jd_count
    assert jd_ra.title == initial_jd_title
    assert rec_a.recruiter_profile.company_name == "Alpha Corp"


def test_recruiter_blocked_from_all_candidate_endpoints(client, db_session, isolated_actors, isolated_resources):
    """A Recruiter must receive 403 on every candidate endpoint and mutate zero DB state."""
    rec_a = isolated_actors["rec_a"]
    cand_a = isolated_actors["cand_a"]
    res_ca_1 = isolated_resources["res_ca_1"]
    res_ca_2 = isolated_resources["res_ca_2"]

    with mock_firebase_user(rec_a):
        assert client.get("/api/candidate/resumes", headers=auth_headers()).status_code == 403
        assert client.get(f"/api/candidate/resumes/{res_ca_1.id}", headers=auth_headers()).status_code == 403
        assert client.get(
            f"/api/candidate/resumes/compare?v1={res_ca_1.id}&v2={res_ca_2.id}",
            headers=auth_headers(),
        ).status_code == 403
        assert client.put(
            f"/api/candidate/resumes/{res_ca_1.id}/label",
            headers=auth_headers(),
            json={"label": "Tampered"},
        ).status_code == 403
        assert client.delete(f"/api/candidate/resumes/{res_ca_1.id}", headers=auth_headers()).status_code == 403
        assert client.put(
            f"/api/candidate/resumes/{res_ca_1.id}/recommendations/rec-1",
            headers=auth_headers(),
            json={"status": "COMPLETED"},
        ).status_code == 403
        assert client.get("/api/candidate/stats", headers=auth_headers()).status_code == 403
        assert client.patch(
            "/api/candidate/profile",
            headers=auth_headers(),
            json={"current_domain": "Tampered"},
        ).status_code == 403
        assert client.post(
            "/api/candidate/process",
            headers=auth_headers(),
            data={"job_description": "Test JD"},
            files={"resume": ("test.pdf", BytesIO(b"%PDF-1.4 test"), "application/pdf")},
        ).status_code == 403

    db_session.refresh(res_ca_1)
    db_session.refresh(cand_a)
    assert res_ca_1.label == "Cand A v1"
    assert res_ca_1.status == ResumeStatus.ACTIVE
    assert cand_a.candidate_profile.current_domain == "Backend"


def test_unassigned_user_blocked_from_role_endpoints(client, isolated_actors, isolated_resources):
    """An UNASSIGNED user must receive 403 on both candidate and recruiter endpoints."""
    unassigned = isolated_actors["unassigned"]
    res_ca_1 = isolated_resources["res_ca_1"]
    jd_ra = isolated_resources["jd_ra_active"]

    with mock_firebase_user(unassigned):
        assert client.get("/api/candidate/resumes", headers=auth_headers()).status_code == 403
        assert client.get(f"/api/candidate/resumes/{res_ca_1.id}", headers=auth_headers()).status_code == 403
        assert client.get("/api/recruiter/jobs", headers=auth_headers()).status_code == 403
        assert client.delete(f"/api/recruiter/jobs/{jd_ra.id}", headers=auth_headers()).status_code == 403


# ==============================================================================
# 3. SAME-ROLE CROSS-USER IDOR / BOLA TESTS
# ==============================================================================

def test_candidate_idor_resumes_and_nested_recommendations(client, db_session, isolated_actors, isolated_resources):
    """Candidate B cannot list, read, compare, relabel, delete, or update recommendations on Candidate A's resumes."""
    cand_b = isolated_actors["cand_b"]
    res_ca_1 = isolated_resources["res_ca_1"]
    res_ca_2 = isolated_resources["res_ca_2"]
    res_cb_1 = isolated_resources["res_cb_1"]
    scan_ca_1 = isolated_resources["scan_ca_1"]

    with mock_firebase_user(cand_b):
        # List returns only Candidate B's resume
        list_resp = client.get("/api/candidate/resumes", headers=auth_headers())
        assert list_resp.status_code == 200
        returned_ids = {r["id"] for r in list_resp.json()}
        assert returned_ids == {res_cb_1.id}

        # Direct detail read of Candidate A's resume -> 404
        assert client.get(f"/api/candidate/resumes/{res_ca_1.id}", headers=auth_headers()).status_code == 404

        # Compare involving Candidate A's resume -> 404
        assert client.get(
            f"/api/candidate/resumes/compare?v1={res_cb_1.id}&v2={res_ca_1.id}",
            headers=auth_headers(),
        ).status_code == 404
        assert client.get(
            f"/api/candidate/resumes/compare?v1={res_ca_1.id}&v2={res_ca_2.id}",
            headers=auth_headers(),
        ).status_code == 404

        # Update label on Candidate A's resume -> 404
        assert client.put(
            f"/api/candidate/resumes/{res_ca_1.id}/label",
            headers=auth_headers(),
            json={"label": "Hacked Label"},
        ).status_code == 404

        # Delete Candidate A's resume -> 404
        assert client.delete(f"/api/candidate/resumes/{res_ca_1.id}", headers=auth_headers()).status_code == 404

        # Nested recommendation status update on Candidate A's resume -> 404
        assert client.put(
            f"/api/candidate/resumes/{res_ca_1.id}/recommendations/rec-1",
            headers=auth_headers(),
            json={"status": "DISMISSED", "accepted_by_user": True},
        ).status_code == 404

        # Stats scoped strictly to Candidate B (64.0, not Candidate A's 91.0)
        stats_resp = client.get("/api/candidate/stats", headers=auth_headers())
        assert stats_resp.status_code == 200
        assert stats_resp.json()["latest_ats_score"] == 64.0

    # Verify zero DB mutations on Candidate A's resources
    db_session.refresh(res_ca_1)
    db_session.refresh(scan_ca_1)
    assert res_ca_1.label == "Cand A v1"
    assert res_ca_1.status == ResumeStatus.ACTIVE
    assert scan_ca_1.analysis_metadata["recommendations"]["list"][0]["status"] == "ACTIVE"
    assert scan_ca_1.analysis_metadata["recommendations"]["list"][0]["accepted_by_user"] is False


def test_recruiter_idor_job_descriptions(client, db_session, isolated_actors, isolated_resources):
    """Recruiter B cannot list, update, restore, archive, delete, or process using Recruiter A's JDs."""
    rec_b = isolated_actors["rec_b"]
    jd_ra_active = isolated_resources["jd_ra_active"]
    jd_ra_archived = isolated_resources["jd_ra_archived"]
    jd_rb_active = isolated_resources["jd_rb_active"]

    with mock_firebase_user(rec_b):
        # List (including archived) returns only Recruiter B's JDs
        list_resp = client.get("/api/recruiter/jobs?include_archived=true", headers=auth_headers())
        assert list_resp.status_code == 200
        returned_ids = {j["id"] for j in list_resp.json()}
        assert returned_ids == {jd_rb_active.id}

        # Update Recruiter A's JD -> 404
        assert client.put(
            f"/api/recruiter/jobs/{jd_ra_active.id}",
            headers=auth_headers(),
            data={"title": "Stolen Title", "description": "Stolen Description"},
        ).status_code == 404

        # Restore Recruiter A's archived JD -> 404
        assert client.post(
            f"/api/recruiter/jobs/{jd_ra_archived.id}/restore",
            headers=auth_headers(),
        ).status_code == 404

        # Soft-delete (archive) Recruiter A's JD -> 404
        assert client.delete(f"/api/recruiter/jobs/{jd_ra_active.id}", headers=auth_headers()).status_code == 404

        # Permanent delete Recruiter A's JD -> 404
        assert client.delete(f"/api/recruiter/jobs/{jd_ra_active.id}/delete", headers=auth_headers()).status_code == 404

        # Screen resumes referencing Recruiter A's jd_id -> 404
        assert client.post(
            "/api/recruiter/process",
            headers=auth_headers(),
            data={"jd_id": str(jd_ra_active.id)},
            files={"resumes": ("test.pdf", BytesIO(b"%PDF-1.4 test"), "application/pdf")},
        ).status_code == 404

    # Verify zero DB mutations on Recruiter A's JDs
    db_session.refresh(jd_ra_active)
    db_session.refresh(jd_ra_archived)
    assert jd_ra_active.title == "Rec A Active JD"
    assert jd_ra_active.is_archived is False
    assert jd_ra_archived.is_archived is True


def test_recruiter_idor_screening_history_and_stats(client, isolated_actors, isolated_resources):
    """Recruiter B cannot list or view Recruiter A's screening history tasks or stats."""
    rec_b = isolated_actors["rec_b"]
    task_ra = isolated_resources["task_ra"]
    task_rb = isolated_resources["task_rb"]

    with mock_firebase_user(rec_b):
        hist_resp = client.get("/api/recruiter/history", headers=auth_headers())
        assert hist_resp.status_code == 200
        task_ids = {t["id"] for t in hist_resp.json()}
        assert task_ids == {task_rb.id}

        # Direct detail read of Recruiter A's task -> 404
        assert client.get(f"/api/recruiter/history/{task_ra.id}", headers=auth_headers()).status_code == 404

        # Stats scoped strictly to Recruiter B (1 candidate, avg 55.0)
        stats_resp = client.get("/api/recruiter/stats", headers=auth_headers())
        assert stats_resp.status_code == 200
        assert stats_resp.json()["total_candidates_screened"] == 1
        assert stats_resp.json()["average_ats_score"] == 55.0


def test_same_role_profile_updates_strictly_scoped(client, db_session, isolated_actors):
    """Updating profile as Candidate B or Recruiter B never affects Candidate A or Recruiter A."""
    cand_a = isolated_actors["cand_a"]
    cand_b = isolated_actors["cand_b"]
    rec_a = isolated_actors["rec_a"]
    rec_b = isolated_actors["rec_b"]

    with mock_firebase_user(cand_b):
        resp = client.patch(
            "/api/candidate/profile",
            headers=auth_headers(),
            json={"display_name": "Updated Cand B"},
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == cand_b.id

    with mock_firebase_user(rec_b):
        resp = client.patch(
            "/api/recruiter/profile",
            headers=auth_headers(),
            json={"company_name": "Updated Beta Corp"},
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == rec_b.id

    db_session.refresh(cand_a)
    db_session.refresh(rec_a)
    assert cand_a.display_name == "Candidate A"
    assert rec_a.recruiter_profile.company_name == "Alpha Corp"


# ==============================================================================
# 4. CLIENT-SUPPLIED ROLE / OWNERSHIP / PRIVILEGE ESCALATION TESTS
# ==============================================================================

def test_profile_patch_rejects_extra_role_and_ownership_fields(client, db_session, isolated_actors):
    """Extra fields (role, user_id, id, firebase_uid, profile_completed) are rejected with 422."""
    cand_a = isolated_actors["cand_a"]
    rec_a = isolated_actors["rec_a"]

    with mock_firebase_user(cand_a):
        resp = client.patch(
            "/api/candidate/profile",
            headers=auth_headers(),
            json={
                "display_name": "Legit",
                "role": "RECRUITER",
                "user_id": rec_a.id,
                "id": rec_a.id,
                "firebase_uid": rec_a.firebase_uid,
                "profile_completed": False,
            },
        )
        assert resp.status_code == 422

    with mock_firebase_user(rec_a):
        resp = client.patch(
            "/api/recruiter/profile",
            headers=auth_headers(),
            json={
                "company_name": "Legit Corp",
                "role": "CANDIDATE",
                "user_id": cand_a.id,
                "firebase_uid": cand_a.firebase_uid,
            },
        )
        assert resp.status_code == 422

    db_session.refresh(cand_a)
    db_session.refresh(rec_a)
    assert cand_a.role == UserRole.CANDIDATE
    assert cand_a.display_name == "Candidate A"
    assert rec_a.role == UserRole.RECRUITER
    assert rec_a.recruiter_profile.company_name == "Alpha Corp"


def test_signup_ignores_client_supplied_role_and_profile_completed(client, db_session):
    """POST /api/auth/signup always provisions UNASSIGNED with profile_completed=False."""
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": "escalate@example.com",
            "password": "StrongPassword123!",
            "role": "RECRUITER",
            "profile_completed": True,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["role"] == "UNASSIGNED"
    assert data["profile_completed"] is False

    db_user = db_session.query(User).filter(User.email == "escalate@example.com").first()
    assert db_user is not None
    assert db_user.role == UserRole.UNASSIGNED
    assert db_user.profile_completed is False


def test_onboarding_blocks_role_reassignment_and_unassigned_role(client, db_session, isolated_actors):
    """Completed users cannot re-onboard to switch roles; unassigned users cannot onboard as UNASSIGNED."""
    cand_a = isolated_actors["cand_a"]
    unassigned = isolated_actors["unassigned"]

    with mock_firebase_user(cand_a):
        resp = client.post(
            "/api/onboarding",
            headers=auth_headers(),
            json={
                "role": "RECRUITER",
                "question_1": "Hijack Corp",
                "question_2": "STARTUP",
                "question_3": "Tech",
            },
        )
        assert resp.status_code == 400

    db_session.refresh(cand_a)
    assert cand_a.role == UserRole.CANDIDATE
    assert db_session.query(RecruiterProfile).filter(RecruiterProfile.user_id == cand_a.id).first() is None

    with mock_firebase_user(unassigned):
        resp = client.post(
            "/api/onboarding",
            headers=auth_headers(),
            json={
                "role": "UNASSIGNED",
                "question_1": "a",
                "question_2": "b",
                "question_3": "c",
            },
        )
        assert resp.status_code == 400

    db_session.refresh(unassigned)
    assert unassigned.role == UserRole.UNASSIGNED
    assert unassigned.profile_completed is False


def test_get_profile_ignores_spoofed_identity_query_params(client, isolated_actors):
    """GET /api/profile resolves identity strictly from verified token, ignoring query params."""
    cand_a = isolated_actors["cand_a"]
    rec_a = isolated_actors["rec_a"]

    with mock_firebase_user(cand_a):
        resp = client.get(
            f"/api/profile?user_id={rec_a.id}&firebase_uid={rec_a.firebase_uid}",
            headers=auth_headers(),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == cand_a.id
        assert data["email"] == cand_a.email
        assert data["role"] == "CANDIDATE"
