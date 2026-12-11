from unittest.mock import patch
import pytest
from fastapi import status
from backend.models.models import User
from backend.models.enums import UserRole
from backend.dependencies.auth_utils import get_password_hash
from backend.services.document_service import extract_text

def test_signup_success(client, db_session):
    response = client.post(
        "/api/auth/signup",
        json={"email": "newuser@example.com", "password": "securepassword", "role": "CANDIDATE"}
    )

    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["email"] == "newuser@example.com"
    assert data["role"] == "UNASSIGNED"
    assert data["profile_completed"] is False

    # Verify user was created in db with UNASSIGNED role
    user = db_session.query(User).filter(User.email == "newuser@example.com").first()
    assert user is not None
    assert user.email == "newuser@example.com"
    assert user.role == UserRole.UNASSIGNED

def test_signup_cannot_assign_privileged_role(client, db_session):
    response = client.post(
        "/api/auth/signup",
        json={"email": "attacker@example.com", "password": "securepassword", "role": "RECRUITER"}
    )

    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["role"] == "UNASSIGNED"

    user = db_session.query(User).filter(User.email == "attacker@example.com").first()
    assert user is not None
    assert user.role == UserRole.UNASSIGNED

def test_deprecated_login_returns_410(client):
    response = client.post(
        "/api/auth/login",
        json={"email": "test@example.com", "password": "testpassword123"}
    )
    assert response.status_code == status.HTTP_410_GONE
    assert "Firebase" in response.json()["detail"]

def test_deprecated_google_login_returns_410(client):
    response = client.post(
        "/api/auth/google",
        json={"id_token": "fake_id_token"}
    )
    assert response.status_code == status.HTTP_410_GONE
    assert "Firebase" in response.json()["detail"]

def test_extract_text_rejects_arbitrary_extension():
    with pytest.raises(ValueError, match="Unsupported file format"):
        extract_text(b"plain text payload", "notes.txt")

def test_candidate_process_rejects_unsupported_extension(client, db_session):
    cand = User(
        firebase_uid="cand_ext_uid",
        email="cand_ext@example.com",
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(cand)
    db_session.commit()

    with patch("backend.dependencies.auth_deps.verify_firebase_id_token") as mock_verify:
        mock_verify.return_value = {"uid": cand.firebase_uid, "email": cand.email, "email_verified": True}
        response = client.post(
            "/api/candidate/process",
            headers={"Authorization": "Bearer valid_token"},
            data={"job_description": "Python engineer"},
            files={"resume": ("malicious.txt", b"hello world", "text/plain")},
        )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Unsupported file format" in response.json()["detail"]

def test_candidate_process_rejects_oversized_upload(client, db_session, monkeypatch):
    from backend.config import settings
    monkeypatch.setattr(settings, "MAX_FILE_SIZE", 1024)

    cand = User(
        firebase_uid="cand_size_uid",
        email="cand_size@example.com",
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(cand)
    db_session.commit()

    with patch("backend.dependencies.auth_deps.verify_firebase_id_token") as mock_verify:
        mock_verify.return_value = {"uid": cand.firebase_uid, "email": cand.email, "email_verified": True}
        response = client.post(
            "/api/candidate/process",
            headers={"Authorization": "Bearer valid_token"},
            data={"job_description": "Python engineer"},
            files={"resume": ("big.pdf", b"%PDF-1.4 " + b"A" * 2048, "application/pdf")},
        )
    assert response.status_code == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE

def test_candidate_label_update_schema_validation(client, db_session):
    cand = User(
        firebase_uid="cand_lbl_uid",
        email="cand_lbl@example.com",
        role=UserRole.CANDIDATE,
        profile_completed=True,
    )
    db_session.add(cand)
    db_session.commit()

    with patch("backend.dependencies.auth_deps.verify_firebase_id_token") as mock_verify:
        mock_verify.return_value = {"uid": cand.firebase_uid, "email": cand.email, "email_verified": True}
        empty_res = client.put(
            "/api/candidate/resumes/1/label",
            headers={"Authorization": "Bearer valid_token"},
            json={"label": "   "},
        )
        assert empty_res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

        long_res = client.put(
            "/api/candidate/resumes/1/label",
            headers={"Authorization": "Bearer valid_token"},
            json={"label": "A" * 256},
        )
        assert long_res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

def test_signup_existing_email(client, db_session):
    # Create existing user
    existing_user = User(
        email="existing@example.com",
        hashed_password=get_password_hash("password123"),
        role=UserRole.CANDIDATE,
        profile_completed=False
    )
    db_session.add(existing_user)
    db_session.commit()

    response = client.post(
        "/api/auth/signup",
        json={"email": "existing@example.com", "password": "securepassword", "role": "CANDIDATE"}
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json()["detail"] == "Email already registered"

    # Verify no duplicate user was created in the database
    users = db_session.query(User).filter(User.email == "existing@example.com").all()
    assert len(users) == 1
