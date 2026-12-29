from pathlib import Path
import pytest

from backend.dependencies.auth_deps import get_current_user
from backend.dependencies.auth_utils import get_password_hash
from backend.main import app
from backend.models.enums import CompanyType, ResumeStatus, UserRole
from backend.models.models import (
    CandidateProfile,
    JobDescription,
    RecruiterProfile,
    Resume,
    ScreeningTask,
    User,
)


def _make_user(db_session, email: str, role: UserRole, profile_completed: bool = True) -> User:
    user = User(
        email=email,
        hashed_password=get_password_hash("StrongPass123!"),
        role=role,
        profile_completed=profile_completed,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _override_user(user: User):
    app.dependency_overrides[get_current_user] = lambda: user


# =============================================================================
# 1. SQL Injection & Parameterized Query Verification
# =============================================================================


def test_sqli_strings_in_numeric_query_and_path_params_rejected(client, db_session):
    recruiter = _make_user(db_session, "rec_sqli@example.com", UserRole.RECRUITER)
    _override_user(recruiter)
    try:
        r1 = client.get("/api/recruiter/history?limit=10%20OR%201=1")
        assert r1.status_code == 422

        r2 = client.get("/api/recruiter/history?offset=0;%20DROP%20TABLE%20users;--")
        assert r2.status_code == 422

        r3 = client.get("/api/recruiter/history/1%20OR%201=1")
        assert r3.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    candidate = _make_user(db_session, "cand_sqli@example.com", UserRole.CANDIDATE)
    _override_user(candidate)
    try:
        r4 = client.get("/api/candidate/resumes/compare?v1=1%20OR%201=1&v2=2")
        assert r4.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_sqli_payload_in_jd_and_label_stored_literally_without_sql_execution(client, db_session):
    recruiter = _make_user(db_session, "rec_sqli_body@example.com", UserRole.RECRUITER)
    _override_user(recruiter)
    sqli_payload = "'; DROP TABLE job_descriptions; --"
    try:
        resp = client.post(
            "/api/recruiter/jobs",
            data={"title": sqli_payload, "description": f"Need Python {sqli_payload}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["title"] == sqli_payload

        # Table still exists and contains exactly the created row
        rows = db_session.query(JobDescription).filter(JobDescription.owner_id == recruiter.id).all()
        assert len(rows) == 1
        assert rows[0].title == sqli_payload
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    candidate = _make_user(db_session, "cand_sqli_label@example.com", UserRole.CANDIDATE)
    resume = Resume(
        candidate_id=candidate.id,
        original_filename="cv.pdf",
        extracted_text="Python FastAPI",
        version=1,
        label="v1",
        status=ResumeStatus.ACTIVE,
    )
    db_session.add(resume)
    db_session.commit()
    db_session.refresh(resume)

    _override_user(candidate)
    try:
        resp2 = client.put(
            f"/api/candidate/resumes/{resume.id}/label",
            json={"label": sqli_payload},
        )
        assert resp2.status_code == 200
        assert resp2.json()["label"] == sqli_payload
        db_session.refresh(resume)
        assert resume.label == sqli_payload
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# =============================================================================
# 2. Pagination Bounds
# =============================================================================


def test_recruiter_history_pagination_bounds_clamped(client, db_session):
    recruiter = _make_user(db_session, "rec_page@example.com", UserRole.RECRUITER)
    for i in range(5):
        db_session.add(
            ScreeningTask(
                recruiter_id=recruiter.id,
                role=f"Role {i}",
                job_description="Python SQL",
                resume_count=1,
                ranked_results=[],
            )
        )
    db_session.commit()

    _override_user(recruiter)
    try:
        # Huge limit and negative offset are safely clamped without error
        r_huge = client.get("/api/recruiter/history?limit=999999&offset=-50")
        assert r_huge.status_code == 200
        assert len(r_huge.json()) == 5

        # Zero/negative limit is clamped to minimum 1
        r_zero = client.get("/api/recruiter/history?limit=0&offset=0")
        assert r_zero.status_code == 200
        assert len(r_zero.json()) == 1
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# =============================================================================
# 3. Mass Assignment & Role-Field Rejection
# =============================================================================


def test_candidate_profile_patch_rejects_extra_and_role_fields(client, db_session):
    candidate = _make_user(db_session, "cand_mass@example.com", UserRole.CANDIDATE)
    db_session.add(
        CandidateProfile(
            user_id=candidate.id,
            current_status="Student",
            field_of_study="CS",
            current_domain="Backend",
        )
    )
    db_session.commit()

    _override_user(candidate)
    try:
        for extra_payload in [
            {"role": "RECRUITER"},
            {"profile_completed": False},
            {"id": 9999, "display_name": "Attacker"},
            {"is_admin": True},
        ]:
            resp = client.patch("/api/candidate/profile", json=extra_payload)
            assert resp.status_code == 422

        db_session.refresh(candidate)
        assert candidate.role == UserRole.CANDIDATE
        assert candidate.profile_completed is True
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_recruiter_profile_patch_rejects_extra_and_role_fields(client, db_session):
    recruiter = _make_user(db_session, "rec_mass@example.com", UserRole.RECRUITER)
    db_session.add(
        RecruiterProfile(
            user_id=recruiter.id,
            company_name="Acme",
            company_type=CompanyType.STARTUP,
            hiring_domain="Engineering",
        )
    )
    db_session.commit()

    _override_user(recruiter)
    try:
        for extra_payload in [
            {"role": "CANDIDATE"},
            {"user_id": 1},
            {"profile_completed": False, "company_name": "NewCo"},
        ]:
            resp = client.patch("/api/recruiter/profile", json=extra_payload)
            assert resp.status_code == 422

        db_session.refresh(recruiter)
        assert recruiter.role == UserRole.RECRUITER
        assert recruiter.profile_completed is True
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_signup_ignores_client_supplied_role_field(client, db_session):
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": "new_signup@example.com",
            "password": "StrongPassword123!",
            "role": "RECRUITER",
            "profile_completed": True,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["role"] == UserRole.UNASSIGNED.value
    assert data["profile_completed"] is False


def test_completed_onboarding_rejects_role_change(client, db_session):
    candidate = _make_user(db_session, "cand_onb@example.com", UserRole.CANDIDATE, profile_completed=True)
    _override_user(candidate)
    try:
        resp = client.post(
            "/api/onboarding",
            json={
                "role": "RECRUITER",
                "question_1": "EvilCorp",
                "question_2": "Startup",
                "question_3": "AI",
            },
        )
        assert resp.status_code == 400
        db_session.refresh(candidate)
        assert candidate.role == UserRole.CANDIDATE
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_whitespace_and_null_inputs_rejected(client, db_session):
    candidate = _make_user(db_session, "cand_ws@example.com", UserRole.CANDIDATE)
    resume = Resume(
        candidate_id=candidate.id,
        original_filename="cv.pdf",
        extracted_text="Python",
        version=1,
        label="v1",
        status=ResumeStatus.ACTIVE,
    )
    db_session.add(resume)
    db_session.commit()
    db_session.refresh(resume)

    _override_user(candidate)
    try:
        r1 = client.patch("/api/candidate/profile", json={"display_name": "   "})
        assert r1.status_code == 422

        r2 = client.patch("/api/candidate/profile", json={"current_domain": None})
        assert r2.status_code == 422

        r3 = client.put(f"/api/candidate/resumes/{resume.id}/label", json={"label": "   "})
        assert r3.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# =============================================================================
# 4. Synthetic XSS Payloads in API Data & Frontend Sink Verification
# =============================================================================


def test_synthetic_xss_payload_stored_and_returned_as_data_without_execution(client, db_session):
    recruiter = _make_user(db_session, "rec_xss@example.com", UserRole.RECRUITER)
    _override_user(recruiter)
    xss_payload = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
    try:
        create_resp = client.post(
            "/api/recruiter/jobs",
            data={"title": xss_payload, "description": f"Role description {xss_payload}"},
        )
        assert create_resp.status_code == 200
        assert create_resp.json()["title"] == xss_payload

        list_resp = client.get("/api/recruiter/jobs")
        assert list_resp.status_code == 200
        jobs = list_resp.json()
        assert any(j["title"] == xss_payload for j in jobs)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_frontend_xss_escaping_and_url_sanitization_guards_present():
    repo_root = Path(__file__).resolve().parents[2]
    utils_js = (repo_root / "frontend" / "assets" / "js" / "utils.js").read_text(encoding="utf-8")
    candidate_js = (repo_root / "frontend" / "assets" / "js" / "pages" / "candidate.js").read_text(encoding="utf-8")
    recruiter_js = (repo_root / "frontend" / "assets" / "js" / "pages" / "recruiter.js").read_text(encoding="utf-8")

    # Verify utils.js escapes all 5 critical HTML characters and blocks dangerous URL schemes
    for token in ["&amp;", "&lt;", "&gt;", "&quot;", "&#39;", "javascript|data|vbscript"]:
        assert token in utils_js

    # Verify candidate.js XAI and recommendation sinks escape dynamic fields including comp.status
    assert "${escapeHTML(displayStatus)}" in candidate_js
    assert "${escapeHTML(rec.title)}" in candidate_js
    assert "${escapeHTML(rec.description)}" in candidate_js
    assert "${escapeHTML(xaiData.overall_summary" in candidate_js
    assert "${escapeHTML(whyAwarded)}" in candidate_js
    assert "${escapeHTML(whyDeducted)}" in candidate_js

    # Verify recruiter.js XAI and URL sinks use escapeHTML and sanitizeUrl
    assert "${escapeHTML(displayStatus)}" in recruiter_js
    assert "${escapeHTML(overallSummary)}" in recruiter_js
    assert "sanitizeUrl(cand.linkedin)" in recruiter_js
    assert "sanitizeUrl(cand.github)" in recruiter_js
