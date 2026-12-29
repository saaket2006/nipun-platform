import importlib
from unittest.mock import patch

import pytest

from backend.database import database as db_mod


def test_normalize_database_url_postgres_scheme():
    assert db_mod.normalize_database_url("postgres://u:p@host:5432/db") == "postgresql://u:p@host:5432/db"


def test_normalize_database_url_appends_sslmode_when_requested():
    out = db_mod.normalize_database_url("postgresql://u:p@host/db", sslmode="require")
    assert out == "postgresql://u:p@host/db?sslmode=require"

    # With existing query string uses '&'
    out2 = db_mod.normalize_database_url("postgresql://u:p@host/db?application_name=nipun", sslmode="require")
    assert out2 == "postgresql://u:p@host/db?application_name=nipun&sslmode=require"

    # Does not duplicate sslmode if already present
    out3 = db_mod.normalize_database_url("postgresql://u:p@host/db?sslmode=verify-full", sslmode="require")
    assert out3 == "postgresql://u:p@host/db?sslmode=verify-full"


def test_normalize_database_url_rejects_non_postgres():
    with pytest.raises(ValueError, match="only PostgreSQL URLs are supported"):
        db_mod.normalize_database_url("mysql://u:p@host/db")


def test_get_direct_database_url_prefers_direct_with_fallback():
    with patch.object(db_mod.settings, "DIRECT_DATABASE_URL", "postgres://u:p@direct-host/db"), \
         patch.object(db_mod.settings, "DB_SSLMODE", "require"):
        assert db_mod.get_direct_database_url() == "postgresql://u:p@direct-host/db?sslmode=require"

    with patch.object(db_mod.settings, "DIRECT_DATABASE_URL", ""):
        assert db_mod.get_direct_database_url() == db_mod.DATABASE_URL


def test_create_db_engine_passes_pool_settings_for_postgres():
    with patch.object(db_mod, "create_engine") as mock_ce, \
         patch.object(db_mod.settings, "DB_POOL_SIZE", 4), \
         patch.object(db_mod.settings, "DB_MAX_OVERFLOW", 6), \
         patch.object(db_mod.settings, "DB_POOL_TIMEOUT", 20), \
         patch.object(db_mod.settings, "DB_POOL_RECYCLE", 180), \
         patch.object(db_mod.settings, "DB_CONNECT_TIMEOUT", 8):
        db_mod.create_db_engine("postgresql://u:p@host/db?sslmode=require")
        mock_ce.assert_called_once_with(
            "postgresql://u:p@host/db?sslmode=require",
            pool_pre_ping=True,
            pool_size=4,
            max_overflow=6,
            pool_timeout=20,
            pool_recycle=180,
            connect_args={"connect_timeout": 8},
        )


def test_create_db_engine_sqlite_fallback_skips_pg_pool_kwargs():
    with patch.object(db_mod, "create_engine") as mock_ce:
        db_mod.create_db_engine("sqlite:///./fallback.db")
        mock_ce.assert_called_once_with("sqlite:///./fallback.db", pool_pre_ping=True)
