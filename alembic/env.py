from logging.config import fileConfig
from sqlalchemy import pool
from alembic import context

# Import settings, database variables and SQLAlchemy models
from backend.database.database import Base, get_direct_database_url
from backend.models.models import (
    User,
    Resume,
    JobDescription,
    JobDescriptionSnapshot,
    ScanResult,
    RecruiterProfile,
    CandidateProfile,
    ScoringProfile,
    PasswordResetToken,
    ScreeningTask,
)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
target_metadata = Base.metadata

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    configured_url = config.get_main_option("sqlalchemy.url")
    url = configured_url if (configured_url and not configured_url.startswith("driver://")) else get_direct_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    from sqlalchemy import create_engine
    
    configured_url = config.get_main_option("sqlalchemy.url")
    url = configured_url if (configured_url and not configured_url.startswith("driver://")) else get_direct_database_url()
    # Create the engine using the dynamically resolved direct/runtime PostgreSQL URL
    connectable = create_engine(
        url,
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
