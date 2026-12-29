from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.orm import Session
from datetime import timedelta
import datetime
import logging
import urllib.request
import json
import secrets
import hashlib
import jwt as pyjwt
from pydantic import BaseModel

from backend.database.database import get_db
from backend.models.models import User, PasswordResetToken
from backend.models.enums import UserRole
from backend.schemas.schemas import (
    UserCreate, UserLogin, Token, UserResponse,
    ForgotPasswordRequest, ForgotPasswordResponse,
    ResetPasswordRequest, ResetPasswordResponse
)
from backend.dependencies.auth_utils import get_password_hash, verify_password, create_access_token
from backend.dependencies.auth_deps import get_current_user
from backend.services.email_service import send_password_reset_email
from backend.config import settings
from backend.limiter import limiter
from backend.logging_config import mask_email, sanitize_log_value, log_security_event

logger = logging.getLogger("resume_screener")

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/signup", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def signup(request: Request, user_in: UserCreate, db: Session = Depends(get_db)):
    """Registers a new user inside the database with profile_completed = False and UserRole.UNASSIGNED."""
    logger.info("Sign up attempt for email: %s", mask_email(user_in.email))
    existing_user = db.query(User).filter(User.email == user_in.email).first()
    if existing_user:
        log_security_event("auth_signup_duplicate", level=logging.WARNING, email=user_in.email, detail="Email already registered")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    hashed_pwd = get_password_hash(user_in.password)
    user = User(
        email=user_in.email,
        hashed_password=hashed_pwd,
        role=UserRole.UNASSIGNED,
        profile_completed=False
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info(
        "Successfully registered user_id=%s email=%s with profile_completed: False and role: %s",
        user.id,
        mask_email(user.email),
        sanitize_log_value(str(user.role)),
    )
    return user

@router.post("/login", status_code=status.HTTP_410_GONE)
@limiter.limit("15/minute")
def login(request: Request, credentials: UserLogin, db: Session = Depends(get_db)):
    """Deprecated legacy HS256 login endpoint. Standardized on Firebase Authentication."""
    log_security_event("auth_deprecated_login", level=logging.WARNING, email=credentials.email, detail="Deprecated /api/auth/login called")
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy password login is deprecated. Please authenticate using Firebase Authentication.",
    )

@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """Retrieves the authenticated user's profile details."""
    return current_user

# Helper schema for Google Login
class GoogleLoginRequest(BaseModel):
    id_token: str

# Cache for Google JWKs public certs
_certs_cache = {}
_certs_expiry = 0

def fetch_google_certs():
    global _certs_cache, _certs_expiry
    import time
    now = time.time()
    if not _certs_cache or now > _certs_expiry:
        try:
            with urllib.request.urlopen("https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com", timeout=5) as response:
                _certs_cache = json.loads(response.read().decode("utf-8"))
                _certs_expiry = now + 3600  # Cache for 1 hour
        except Exception as e:
            logger.error("Failed to fetch Google certificates: %s", sanitize_log_value(str(e)))
            if not _certs_cache:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Failed to retrieve Google authentication certificates"
                )
    return _certs_cache

def verify_firebase_token(id_token: str) -> dict:
    try:
        header = pyjwt.get_unverified_header(id_token)
        kid = header.get("kid")
        if not kid:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Token missing kid header")
            
        certs = fetch_google_certs()
        cert_pem = certs.get(kid)
        if not cert_pem:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token kid")
            
        from cryptography.x509 import load_pem_x509_certificate
        try:
            cert_obj = load_pem_x509_certificate(cert_pem.encode())
            public_key = cert_obj.public_key()
        except Exception as e:
            logger.error("Failed to parse X509 certificate: %s", sanitize_log_value(str(e)))
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to load public key from Google certificate"
            )
            
        project_id = settings.FIREBASE_PROJECT_ID
        payload = pyjwt.decode(
            id_token,
            public_key,
            algorithms=["RS256"],
            audience=project_id,
            issuer=f"https://securetoken.google.com/{project_id}",
            leeway=120
        )
        return payload
    except pyjwt.ExpiredSignatureError as e:
        log_security_event("auth_token_expired", level=logging.ERROR, detail=str(e))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google token has expired")
    except pyjwt.InvalidTokenError as e:
        log_security_event("auth_token_invalid", level=logging.ERROR, detail=str(e))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google token")
    except HTTPException as he:
        raise he
    except Exception as e:
        log_security_event("auth_token_verification_error", level=logging.ERROR, detail=str(e))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Token verification failed")

@router.post("/google", status_code=status.HTTP_410_GONE)
@limiter.limit("15/minute")
def google_login(request: Request, payload: GoogleLoginRequest, db: Session = Depends(get_db)):
    """Deprecated legacy HS256 Google login endpoint. Standardized on Firebase Authentication."""
    log_security_event("auth_deprecated_google_login", level=logging.WARNING, detail="Deprecated /api/auth/google called")
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy Google login endpoint is deprecated. Please authenticate using Firebase Authentication and pass the Firebase ID token as a Bearer token.",
    )


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
@limiter.limit("5/minute")
def forgot_password(request: Request, payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    """
    Generates a secure, single-use password reset token and dispatches a reset link.
    Guarantees email enumeration protection by returning an identical response regardless
    of whether the account exists.
    """
    logger.info("Password reset requested for email: %s", mask_email(payload.email))
    user = db.query(User).filter(User.email == payload.email).first()

    if user:
        # Generate cryptographically secure random token (32 bytes = 256 bits entropy)
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = datetime.datetime.utcnow() + timedelta(minutes=settings.PASSWORD_RESET_EXPIRY_MINUTES)

        # Invalidate any prior unused reset tokens for this user
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.is_used == False
        ).update({"is_used": True})

        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires_at,
            is_used=False
        )
        db.add(reset_record)
        db.commit()

        # Build dynamic reset link using configured frontend URL
        reset_link = f"{settings.FRONTEND_URL.rstrip('/')}/#/reset-password?token={raw_token}"
        send_password_reset_email(user.email, reset_link)
    else:
        log_security_event(
            "auth_password_reset_unknown_email",
            level=logging.INFO,
            email=payload.email,
            detail="Enumeration protected",
        )

    return ForgotPasswordResponse(
        message="If an account exists for this email, a password reset link has been sent."
    )


@router.post("/reset-password", response_model=ResetPasswordResponse)
@limiter.limit("5/minute")
def reset_password(request: Request, payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    """
    Validates a secure reset token, updates the user's password using existing bcrypt utility,
    and invalidates the token.
    """
    logger.info("Password reset submission attempt")
    token_hash = hashlib.sha256(payload.token.strip().encode("utf-8")).hexdigest()

    token_record = db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == token_hash
    ).first()

    now = datetime.datetime.utcnow()
    if not token_record or token_record.is_used or token_record.expires_at < now:
        log_security_event(
            "auth_password_reset_invalid_token",
            level=logging.WARNING,
            detail="Invalid, expired, or already-used reset token provided",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token."
        )

    user = db.query(User).filter(User.id == token_record.user_id).first()
    if not user:
        log_security_event(
            "auth_password_reset_missing_user",
            level=logging.WARNING,
            user_id=token_record.user_id,
            detail="Reset token referenced non-existent user",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token."
        )

    # Hash new password using the existing bcrypt password-hashing utility
    user.hashed_password = get_password_hash(payload.new_password)
    token_record.is_used = True
    db.commit()

    log_security_event(
        "auth_password_reset_success",
        level=logging.INFO,
        user_id=user.id,
        email=user.email,
        detail="Successfully reset password",
    )
    return ResetPasswordResponse(
        message="Password has been successfully reset. Please log in with your new password."
    )
