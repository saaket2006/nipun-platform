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


DATABASE_URL = settings.DATABASE_URL

if not DATABASE_URL:
    logger.critical("Startup Configuration Failed: DATABASE_URL is not set.")
    if not settings.DEBUG:
        raise RuntimeError("DATABASE_URL is not set in production. Refusing to start.")
    # We won't raise RuntimeError here to allow the app to boot in dev (e.g. for health checks)
    DATABASE_URL = "sqlite:///./fallback.db" # Fallback so SQLAlchemy doesn't crash on create_engine
else:
    # Normalize legacy postgres:// scheme to postgresql:// for SQLAlchemy compatibility
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

    if not (
        DATABASE_URL.startswith("postgresql://")
        or DATABASE_URL.startswith("postgresql+")
    ):
        logger.critical(
            "Startup Configuration Failed: Unsupported DATABASE_URL configuration. "
            "Configure a valid PostgreSQL connection URL (postgresql:// or postgres://)."
        )
        raise ValueError(
            "Unsupported DATABASE_URL configuration: only PostgreSQL URLs are supported."
        )


def create_db_engine(url: str):
    try:
        return create_engine(url, pool_pre_ping=True)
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
