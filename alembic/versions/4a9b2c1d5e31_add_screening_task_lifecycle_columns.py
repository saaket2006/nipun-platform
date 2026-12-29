"""add_screening_task_lifecycle_columns

Revision ID: 4a9b2c1d5e31
Revises: 3f8a9c1d4e20
Create Date: 2026-12-29 11:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "4a9b2c1d5e31"
down_revision: Union[str, Sequence[str], None] = "3f8a9c1d4e20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add backward-compatible durable lifecycle columns to screening_tasks."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("screening_tasks"):
        # Guards partial legacy SQLite fixtures that stamp pre-3f8a9c1d4e20 without screening_tasks.
        return

    with op.batch_alter_table("screening_tasks") as batch_op:
        batch_op.add_column(
            sa.Column("status", sa.String(length=32), nullable=False, server_default="completed")
        )
        batch_op.add_column(
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3")
        )
        batch_op.add_column(sa.Column("error_message", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("correlation_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("jd_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("profile_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("custom_scoring_config", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("task_payload", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("started_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("completed_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("locked_until", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("updated_at", sa.DateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_screening_tasks_jd_id_job_descriptions",
            "job_descriptions",
            ["jd_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_screening_tasks_status", ["status"], unique=False)
        batch_op.create_index("ix_screening_tasks_correlation_id", ["correlation_id"], unique=False)
        batch_op.create_index("ix_screening_tasks_locked_until", ["locked_until"], unique=False)


def downgrade() -> None:
    """Remove durable lifecycle columns from screening_tasks."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("screening_tasks"):
        return

    with op.batch_alter_table("screening_tasks") as batch_op:
        batch_op.drop_index("ix_screening_tasks_locked_until")
        batch_op.drop_index("ix_screening_tasks_correlation_id")
        batch_op.drop_index("ix_screening_tasks_status")
        batch_op.drop_constraint("fk_screening_tasks_jd_id_job_descriptions", type_="foreignkey")
        batch_op.drop_column("updated_at")
        batch_op.drop_column("locked_until")
        batch_op.drop_column("completed_at")
        batch_op.drop_column("started_at")
        batch_op.drop_column("task_payload")
        batch_op.drop_column("custom_scoring_config")
        batch_op.drop_column("profile_id")
        batch_op.drop_column("jd_id")
        batch_op.drop_column("correlation_id")
        batch_op.drop_column("error_message")
        batch_op.drop_column("max_attempts")
        batch_op.drop_column("attempts")
        batch_op.drop_column("status")
