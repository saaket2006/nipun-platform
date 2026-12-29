import logging
import os
import re
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from backend.config import settings

logger = logging.getLogger("resume_screener")

_URL_CREDENTIALS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^@/\s]+)@")


def _redact_sensitive(text: str) -> str:
    """Redact URL credentials and the configured DATABASE_URL from diagnostic text."""
    redacted = _URL_CREDENTIALS_RE.sub(r"\1***@", text)
    if DATABASE_URL and DATABASE_URL in redacted:
        redacted = redacted.replace(DATABASE_URL, "<redacted-database-url>")
    return redacted


def normalize_database_url(url: str, *, sslmode: str = "") -> str:
    """Normalize PostgreSQL URL scheme and optionally enforce sslmode."""
    normalized = (url or "").strip()
    if normalized.startswith("postgres://"):
        normalized = normalized.replace("postgres://", "postgresql://", 1)
    if not (
        normalized.startswith("postgresql://")
        or normalized.startswith("postgresql+")
    ):
        raise ValueError(
            "Unsupported DATABASE_URL configuration: only PostgreSQL URLs are supported."
        )
    if sslmode and "sslmode=" not in normalized:
        sep = "&" if "?" in normalized else "?"
        normalized = f"{normalized}{sep}sslmode={sslmode}"
    return normalized


DATABASE_URL = settings.DATABASE_URL

if not DATABASE_URL:
    logger.critical("Startup Configuration Failed: DATABASE_URL is not set.")
    if not settings.DEBUG:
        raise RuntimeError("DATABASE_URL is not set in production. Refusing to start.")
    # We won't raise RuntimeError here to allow the app to boot in dev (e.g. for health checks)
    DATABASE_URL = "sqlite:///./fallback.db" # Fallback so SQLAlchemy doesn't crash on create_engine
else:
    try:
        DATABASE_URL = normalize_database_url(DATABASE_URL, sslmode=settings.DB_SSLMODE)
    except ValueError:
        logger.critical(
            "Startup Configuration Failed: Unsupported DATABASE_URL configuration. "
            "Configure a valid PostgreSQL connection URL (postgresql:// or postgres://)."
        )
        raise


def get_direct_database_url() -> str:
    """Return normalized DIRECT_DATABASE_URL for migrations/admin tasks, falling back to DATABASE_URL."""
    raw = (getattr(settings, "DIRECT_DATABASE_URL", "") or "").strip()
    if raw:
        return normalize_database_url(raw, sslmode=settings.DB_SSLMODE)
    return DATABASE_URL


def create_db_engine(url: str):
    try:
        kwargs = {"pool_pre_ping": True}
        if url.startswith("postgresql"):
            kwargs.update(
                {
                    "pool_size": settings.DB_POOL_SIZE,
                    "max_overflow": settings.DB_MAX_OVERFLOW,
                    "pool_timeout": settings.DB_POOL_TIMEOUT,
                    "pool_recycle": settings.DB_POOL_RECYCLE,
                    "connect_args": {"connect_timeout": settings.DB_CONNECT_TIMEOUT},
                }
            )
        return create_engine(url, **kwargs)
    except Exception as e:
        logger.critical(
            "Startup Configuration Failed: Could not initialize database engine (%s). "
            "Verify DATABASE_URL is a valid PostgreSQL connection URL.",
            type(e).__name__,
        )
        raise ValueError("Invalid DATABASE_URL configuration.") from None


engine = create_db_engine(DATABASE_URL)

def check_db_connection() -> bool:
    """Tests connection to the configured database on demand (e.g. startup or health check)."""
    try:
        logger.info("Testing database connection...")
        with engine.connect() as conn:
            pass
        logger.info("Database connection established successfully.")
        return True
    except Exception as e:
        logger.error(
            "Database connection check failed (%s): %s",
            type(e).__name__,
            _redact_sensitive(str(e)),
        )
        return False

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    """FastAPI Dependency to yield a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
