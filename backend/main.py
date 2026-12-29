import logging
from fastapi import FastAPI, UploadFile, File, Form, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from typing import List

from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler
from slowapi.middleware import SlowAPIMiddleware

# Initialize central config and logging
from backend.config import settings
from backend.logging_config import setup_logging, mask_email, log_security_event
from backend.core.monitoring import init_monitoring

setup_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)
init_monitoring()

logger = logging.getLogger("resume_screener")

# Startup configuration validation
if not settings.FIREBASE_PROJECT_ID:
    logger.warning("Startup Configuration Warning: FIREBASE_PROJECT_ID is not configured.")

# Initialize Firebase Admin SDK (lazy singleton)
try:
    from backend.core.firebase import get_firebase_admin_app
    get_firebase_admin_app()
except Exception as fb_err:
    logger.critical("Firebase Admin initialization encountered an error at startup: %s", fb_err)


# Initialize Rate Limiter
from backend.limiter import limiter

# Import Routers & Middleware
from backend.middleware.request_context import RequestContextMiddleware
from backend.routers import auth, candidate, recruiter, onboarding, health as health_router
from backend.dependencies.auth_deps import require_recruiter
from backend.models.models import User
from backend.schemas.schemas import UserProfileResponse
from backend.dependencies.auth_deps import get_current_user

app = FastAPI(
    title=settings.API_TITLE,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

@app.on_event("startup")
def startup_event():
    """Startup event handler: verify database connectivity and seed default profiles."""
    try:
        from backend.database.database import check_db_connection, SessionLocal
        from backend.services.policy.default_profiles import seed_default_profiles

        if check_db_connection():
            db = SessionLocal()
            try:
                seed_default_profiles(db)
                logger.info("Startup Validation: Database seeded with default profiles successfully.")
            except Exception as e:
                logger.error("Could not seed default profiles: %s", e)
            finally:
                db.close()
        else:
            logger.warning("Database connection unavailable at startup. Application will start in degraded mode.")
    except Exception as e:
        logger.error("Startup Validation Error during database initialization: %s", e)

# Set up Rate Limiting Middleware
if not settings.DEBUG and settings.RATE_LIMIT_STORAGE_URI == "memory://":
    logger.warning(
        "Rate Limiter Warning: RATE_LIMIT_STORAGE_URI is set to 'memory://' with DEBUG=False. "
        "Rate limits are process-local and will not be shared across Gunicorn workers."
    )


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    """Log rate-limit violations with sanitized metadata and return SlowAPI's 429 response."""
    log_security_event(
        "rate_limit_exceeded",
        level=logging.WARNING,
        path=request.url.path,
        method=request.method,
        client_ip=request.client.host if request.client else "unknown",
        detail=str(getattr(exc, "detail", "Rate limit exceeded")),
    )
    return _rate_limit_exceeded_handler(request, exc)


app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# Set up CORS Middleware using centralized settings
logger.info(
    "CORS Configuration Initialized: DEBUG=%s, Allowed Origins count=%d, Origins=%s",
    settings.DEBUG,
    len(settings.ALLOWED_ORIGINS),
    settings.ALLOWED_ORIGINS,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "HEAD"],
    allow_headers=["*"],
)
# Registered after CORSMiddleware so it runs outermost and stamps X-Request-ID on all responses (incl. CORS/429).
app.add_middleware(RequestContextMiddleware)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach baseline browser security headers and no-store caching on API responses."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    )

    if request.url.scheme == "https" or not settings.DEBUG:
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )

    if request.url.path.startswith("/api/") and request.method != "OPTIONS":
        response.headers.setdefault("Cache-Control", "no-store")

    return response


# Root and Health check endpoints
@app.get("/")
def read_root():
    return {"message": "Nipun API running."}


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"status": "ok"}


# Register Modular Routers
app.include_router(health_router.router)
app.include_router(auth.router, prefix="/api")
app.include_router(candidate.router, prefix="/api")
app.include_router(recruiter.router, prefix="/api")
app.include_router(onboarding.router, prefix="/api")


from sqlalchemy.orm import Session, joinedload
from backend.database.database import get_db


# Profile Endpoint (retrieves full nested profile details for dashboards)
@app.get("/api/profile", response_model=UserProfileResponse)
def get_profile(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Retrieves the full profile details of the authenticated user."""
    logger.info("Profile retrieval requested for user_id=%s email=%s", current_user.id, mask_email(current_user.email))
    user = (
        db.query(User)
        .options(joinedload(User.recruiter_profile), joinedload(User.candidate_profile))
        .filter(User.id == current_user.id)
        .first()
    )
    return user or current_user


# Legacy Route for 100% backward compatibility
# Delegate directly to the process_resumes function from recruiter router
@app.post("/api/process")
@limiter.limit(settings.RATE_LIMIT)
async def legacy_process_resumes(
    request: Request,
    job_description: str = Form(...),
    resumes: List[UploadFile] = File(...),
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    """Legacy endpoint delegating to recruiter process_resumes. Requires Recruiter authentication."""
    logger.info(
        "Legacy endpoint /api/process called by recruiter user_id=%s email=%s. Routing to recruiter service...",
        current_user.id,
        mask_email(current_user.email),
    )
    return await recruiter.process_resumes(
        request=request,
        job_description=job_description,
        resumes=resumes,
        current_user=current_user,
        db=db,
    )
