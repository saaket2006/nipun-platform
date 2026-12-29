import os
from typing import List, Set
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

class Settings:
    _dev_origins: List[str] = [
        "http://localhost:3000",
        "http://localhost:5000",
        "http://localhost:5500",
        "http://localhost:8000",
        "http://localhost:8085",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5000",
        "http://127.0.0.1:5500",
        "http://127.0.0.1:8000",
        "http://127.0.0.1:8085",
    ]
    _prod_origins: List[str] = [
        "https://nipun-platform.web.app",
        "https://nipun-platform.firebaseapp.com",
    ]

    def __init__(self):
        # API Settings
        self.API_TITLE: str = os.getenv("API_TITLE", "Nipun API")
        self.DEBUG: bool = os.getenv("DEBUG", "False").lower() in ("true", "1", "yes")

        # CORS Settings
        raw_origins: str = os.getenv("ALLOWED_ORIGINS", "")
        if raw_origins.strip():
            self.ALLOWED_ORIGINS: List[str] = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
        else:
            self.ALLOWED_ORIGINS: List[str] = list(self._prod_origins + self._dev_origins if self.DEBUG else self._prod_origins)

        # Rate Limiting
        self.RATE_LIMIT: str = os.getenv("RATE_LIMIT", "5/minute")
        self.RATE_LIMIT_STORAGE_URI: str = (
            os.getenv("RATE_LIMIT_STORAGE_URI", "memory://").strip() or "memory://"
        )

        # File Upload Limits
        self.MAX_FILE_SIZE: int = int(os.getenv("MAX_FILE_SIZE", str(5 * 1024 * 1024)))

        self.ALLOWED_EXTENSIONS: Set[str] = {
            ext.strip().lower() for ext in os.getenv("ALLOWED_EXTENSIONS", ".pdf,.docx").split(",") if ext.strip()
        }

        # Log Level & Observability / Readiness
        self.LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()
        self.LOG_FORMAT: str = os.getenv("LOG_FORMAT", "text").strip().lower() or "text"
        self.SENTRY_DSN: str = os.getenv("SENTRY_DSN", "").strip()
        self.SENTRY_ENVIRONMENT: str = os.getenv("SENTRY_ENVIRONMENT", "").strip()
        self.SENTRY_TRACES_SAMPLE_RATE: float = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.0") or "0.0")
        self.READY_CHECK_TIMEOUT_SECONDS: float = float(os.getenv("READY_CHECK_TIMEOUT_SECONDS", "2.0") or "2.0")

        # Redis, Caching, Idempotency & Background Worker (optional Redis)
        self.REDIS_URL: str = os.getenv("REDIS_URL", "").strip()
        self.REDIS_QUEUE_KEY: str = os.getenv("REDIS_QUEUE_KEY", "nipun:queue:screening").strip() or "nipun:queue:screening"
        self.CACHE_ENABLED: bool = os.getenv("CACHE_ENABLED", "True").lower() in ("true", "1", "yes")
        self.CACHE_DEFAULT_TTL_SECONDS: int = int(os.getenv("CACHE_DEFAULT_TTL_SECONDS", "60"))
        self.CACHE_STATS_TTL_SECONDS: int = int(os.getenv("CACHE_STATS_TTL_SECONDS", "60"))
        self.CACHE_MAX_TTL_SECONDS: int = int(os.getenv("CACHE_MAX_TTL_SECONDS", "300"))
        self.IDEMPOTENCY_ENABLED: bool = os.getenv("IDEMPOTENCY_ENABLED", "True").lower() in ("true", "1", "yes")
        self.IDEMPOTENCY_TTL_SECONDS: int = int(os.getenv("IDEMPOTENCY_TTL_SECONDS", "60"))
        self.IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS: int = int(os.getenv("IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS", "120"))
        self.TASK_MAX_ATTEMPTS: int = int(os.getenv("TASK_MAX_ATTEMPTS", "3"))
        self.TASK_LEASE_SECONDS: int = int(os.getenv("TASK_LEASE_SECONDS", "180"))
        self.TASK_EXECUTION_TIMEOUT_SECONDS: int = int(os.getenv("TASK_EXECUTION_TIMEOUT_SECONDS", "120"))
        self.WORKER_POLL_INTERVAL_SECONDS: float = float(os.getenv("WORKER_POLL_INTERVAL_SECONDS", "2.0"))

        # Database Settings
        # DATABASE_URL: pooled runtime connection (e.g. Neon pooler endpoint)
        # DIRECT_DATABASE_URL: optional direct connection for Alembic/DDL migrations
        self.DATABASE_URL: str = os.getenv("DATABASE_URL", "")
        self.DIRECT_DATABASE_URL: str = os.getenv("DIRECT_DATABASE_URL", "")
        self.DB_POOL_SIZE: int = int(os.getenv("DB_POOL_SIZE", "5"))
        self.DB_MAX_OVERFLOW: int = int(os.getenv("DB_MAX_OVERFLOW", "5"))
        self.DB_POOL_TIMEOUT: int = int(os.getenv("DB_POOL_TIMEOUT", "30"))
        self.DB_POOL_RECYCLE: int = int(os.getenv("DB_POOL_RECYCLE", "300"))
        self.DB_CONNECT_TIMEOUT: int = int(os.getenv("DB_CONNECT_TIMEOUT", "10"))
        self.DB_SSLMODE: str = os.getenv("DB_SSLMODE", "").strip()

        # JWT Authentication Settings (Legacy fallback)
        self._jwt_secret: str = os.getenv("JWT_SECRET", "").strip()
        self.JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
        self.JWT_EXPIRY_MINUTES: int = int(os.getenv("JWT_EXPIRY_MINUTES", "1440"))

        # Firebase Authentication & Admin Settings
        self.FIREBASE_PROJECT_ID: str = os.getenv("FIREBASE_PROJECT_ID", os.getenv("VITE_FIREBASE_PROJECT_ID", "nipun-platform"))
        self.FIREBASE_CREDENTIALS_JSON: str = os.getenv("FIREBASE_CREDENTIALS_JSON", "")
        self.FIREBASE_SERVICE_ACCOUNT_KEY: str = os.getenv("FIREBASE_SERVICE_ACCOUNT_KEY", "")
        self.FIREBASE_SERVICE_ACCOUNT_KEY_PATH: str = os.getenv("FIREBASE_SERVICE_ACCOUNT_KEY_PATH", "")

        # Email & SMTP Settings
        self.EMAIL_USER: str = os.getenv("EMAIL_USER", "")
        self.EMAIL_PASS: str = os.getenv("EMAIL_PASS", "")
        self.SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))

        # Frontend Base URL (for reset links)
        self.FRONTEND_URL: str = os.getenv("FRONTEND_URL", "https://nipun-platform.web.app")

        # Password Reset Security Settings
        self.PASSWORD_RESET_EXPIRY_MINUTES: int = int(os.getenv("PASSWORD_RESET_EXPIRY_MINUTES", "30"))
        self.LOG_RESET_TOKENS: bool = os.getenv("LOG_RESET_TOKENS", "False").lower() in ("true", "1", "yes")

    @property
    def JWT_SECRET(self) -> str:
        """Return configured JWT_SECRET or fail loudly if empty."""
        secret = self._jwt_secret or os.getenv("JWT_SECRET", "").strip()
        if not secret:
            raise RuntimeError("JWT_SECRET is not configured. Refusing to use an empty secret for HS256 signing.")
        return secret


settings = Settings()

