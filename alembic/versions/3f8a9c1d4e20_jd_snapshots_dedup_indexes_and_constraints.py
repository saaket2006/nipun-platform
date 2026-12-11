"""jd_snapshots_dedup_indexes_and_constraints

Revision ID: 3f8a9c1d4e20
Revises: 2d0cabfd21b5
Create Date: 2026-12-11 14:00:00.000000

"""
from typing import Sequence, Union
import hashlib
import datetime

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3f8a9c1d4e20'
down_revision: Union[str, Sequence[str], None] = '2d0cabfd21b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _compute_hash(description: str) -> str:
    return hashlib.sha256((description or "").strip().encode("utf-8")).hexdigest()


def _create_index_if_missing(inspector, index_name: str, table_name: str, columns: list[str]) -> None:
    existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
    if index_name not in existing:
        op.create_index(index_name, table_name, columns, unique=False)


def upgrade() -> None:
    """Upgrade schema: snapshots, content_hash, backfills, FK updates, indexes, unique constraints."""
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = sa.inspect(bind)

    # 1. Create job_description_snapshots table
    op.create_table(
        'job_description_snapshots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('job_description_id', sa.Integer(), nullable=True),
        sa.Column('owner_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('subtitle', sa.String(length=255), nullable=True),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('company', sa.String(length=255), nullable=True),
        sa.Column('optional_notes', sa.Text(), nullable=True),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['job_description_id'], ['job_descriptions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_job_description_snapshots_id'), 'job_description_snapshots', ['id'], unique=False)
    op.create_index(op.f('ix_job_description_snapshots_job_description_id'), 'job_description_snapshots', ['job_description_id'], unique=False)
    op.create_index(op.f('ix_job_description_snapshots_owner_id'), 'job_description_snapshots', ['owner_id'], unique=False)
    op.create_index(op.f('ix_job_description_snapshots_content_hash'), 'job_description_snapshots', ['content_hash'], unique=False)

    # 2. Add content_hash to job_descriptions and backfill existing rows
    op.add_column('job_descriptions', sa.Column('content_hash', sa.String(length=64), nullable=True))
    op.create_index(op.f('ix_job_descriptions_content_hash'), 'job_descriptions', ['content_hash'], unique=False)

    jd_rows = bind.execute(
        sa.text("SELECT id, owner_id, title, subtitle, description, company, optional_notes, created_at FROM job_descriptions")
    ).fetchall()

    jd_hash_map = {}
    for row in jd_rows:
        jd_id, owner_id, title, subtitle, description, company, optional_notes, created_at = row
        c_hash = _compute_hash(description)
        jd_hash_map[jd_id] = c_hash
        bind.execute(
            sa.text("UPDATE job_descriptions SET content_hash = :h WHERE id = :id"),
            {"h": c_hash, "id": jd_id},
        )

    # 3. Add job_description_snapshot_id to scan_results and backfill snapshots for all existing scan_results
    op.add_column('scan_results', sa.Column('job_description_snapshot_id', sa.Integer(), nullable=True))

    scan_jd_ids = [
        r[0]
        for r in bind.execute(
            sa.text("SELECT DISTINCT job_description_id FROM scan_results WHERE job_description_id IS NOT NULL")
        ).fetchall()
    ]

    if scan_jd_ids:
        jd_by_id = {row[0]: row for row in jd_rows}
        snapshots_table = sa.table(
            'job_description_snapshots',
            sa.column('id', sa.Integer),
            sa.column('job_description_id', sa.Integer),
            sa.column('owner_id', sa.Integer),
            sa.column('title', sa.String),
            sa.column('subtitle', sa.String),
            sa.column('description', sa.Text),
            sa.column('company', sa.String),
            sa.column('optional_notes', sa.Text),
            sa.column('content_hash', sa.String),
            sa.column('created_at', sa.DateTime),
        )
        for jd_id in scan_jd_ids:
            row = jd_by_id.get(jd_id)
            if not row:
                continue
            _, owner_id, title, subtitle, description, company, optional_notes, created_at = row
            c_hash = jd_hash_map.get(jd_id) or _compute_hash(description)
            if isinstance(created_at, str):
                try:
                    created_at = datetime.datetime.fromisoformat(created_at)
                except ValueError:
                    created_at = datetime.datetime.utcnow()
            bind.execute(
                snapshots_table.insert().values(
                    job_description_id=jd_id,
                    owner_id=owner_id,
                    title=title,
                    subtitle=subtitle,
                    description=description,
                    company=company,
                    optional_notes=optional_notes,
                    content_hash=c_hash,
                    created_at=created_at or datetime.datetime.utcnow(),
                )
            )
            snap_id = bind.execute(
                sa.text("SELECT id FROM job_description_snapshots WHERE job_description_id = :jd_id ORDER BY id DESC LIMIT 1"),
                {"jd_id": jd_id},
            ).scalar()
            if snap_id is not None:
                bind.execute(
                    sa.text("UPDATE scan_results SET job_description_snapshot_id = :snap_id WHERE job_description_id = :jd_id"),
                    {"snap_id": snap_id, "jd_id": jd_id},
                )

    # 4. Update scan_results FK constraints (job_description_id nullable=True ON DELETE SET NULL, snapshot FK ON DELETE SET NULL)
    if dialect == 'sqlite':
        with op.batch_alter_table('scan_results', recreate='always') as batch_op:
            batch_op.alter_column('job_description_id', existing_type=sa.Integer(), nullable=True)
            batch_op.create_foreign_key(
                'fk_scan_results_job_description_id',
                'job_descriptions',
                ['job_description_id'],
                ['id'],
                ondelete='SET NULL',
            )
            batch_op.create_foreign_key(
                'fk_scan_results_job_description_snapshot_id',
                'job_description_snapshots',
                ['job_description_snapshot_id'],
                ['id'],
                ondelete='SET NULL',
            )
    else:
        for fk in inspector.get_foreign_keys('scan_results'):
            if fk.get('constrained_columns') == ['job_description_id'] and fk.get('name'):
                op.drop_constraint(fk['name'], 'scan_results', type_='foreignkey')
        op.alter_column('scan_results', 'job_description_id', existing_type=sa.Integer(), nullable=True)
        op.create_foreign_key(
            'fk_scan_results_job_description_id',
            'scan_results',
            'job_descriptions',
            ['job_description_id'],
            ['id'],
            ondelete='SET NULL',
        )
        op.create_foreign_key(
            'fk_scan_results_job_description_snapshot_id',
            'scan_results',
            'job_description_snapshots',
            ['job_description_snapshot_id'],
            ['id'],
            ondelete='SET NULL',
        )

    # 5. Add FK indexes
    inspector = sa.inspect(bind)
    _create_index_if_missing(inspector, op.f('ix_resumes_candidate_id'), 'resumes', ['candidate_id'])
    _create_index_if_missing(inspector, op.f('ix_scoring_profiles_created_by'), 'scoring_profiles', ['created_by'])
    _create_index_if_missing(inspector, op.f('ix_job_descriptions_owner_id'), 'job_descriptions', ['owner_id'])
    _create_index_if_missing(inspector, op.f('ix_scan_results_resume_id'), 'scan_results', ['resume_id'])
    _create_index_if_missing(inspector, op.f('ix_scan_results_job_description_id'), 'scan_results', ['job_description_id'])
    _create_index_if_missing(inspector, op.f('ix_scan_results_job_description_snapshot_id'), 'scan_results', ['job_description_snapshot_id'])

    # 6. Add unique constraints
    if dialect == 'sqlite':
        with op.batch_alter_table('resumes', recreate='always') as batch_op:
            batch_op.create_unique_constraint('uq_resumes_candidate_version', ['candidate_id', 'version'])
        with op.batch_alter_table('scoring_profiles', recreate='always') as batch_op:
            batch_op.create_unique_constraint('uq_scoring_profiles_name', ['name'])
    else:
        op.create_unique_constraint('uq_resumes_candidate_version', 'resumes', ['candidate_id', 'version'])
        op.create_unique_constraint('uq_scoring_profiles_name', 'scoring_profiles', ['name'])


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == 'sqlite':
        with op.batch_alter_table('scoring_profiles', recreate='always') as batch_op:
            batch_op.drop_constraint('uq_scoring_profiles_name', type_='unique')
        with op.batch_alter_table('resumes', recreate='always') as batch_op:
            batch_op.drop_constraint('uq_resumes_candidate_version', type_='unique')
    else:
        op.drop_constraint('uq_scoring_profiles_name', 'scoring_profiles', type_='unique')
        op.drop_constraint('uq_resumes_candidate_version', 'resumes', type_='unique')

    op.drop_index(op.f('ix_scan_results_job_description_snapshot_id'), table_name='scan_results')
    op.drop_index(op.f('ix_scan_results_job_description_id'), table_name='scan_results')
    op.drop_index(op.f('ix_scan_results_resume_id'), table_name='scan_results')
    op.drop_index(op.f('ix_job_descriptions_owner_id'), table_name='job_descriptions')
    op.drop_index(op.f('ix_scoring_profiles_created_by'), table_name='scoring_profiles')
    op.drop_index(op.f('ix_resumes_candidate_id'), table_name='resumes')

    if dialect == 'sqlite':
        with op.batch_alter_table('scan_results', recreate='always') as batch_op:
            batch_op.drop_constraint('fk_scan_results_job_description_snapshot_id', type_='foreignkey')
            batch_op.drop_constraint('fk_scan_results_job_description_id', type_='foreignkey')
            batch_op.drop_column('job_description_snapshot_id')
    else:
        op.drop_constraint('fk_scan_results_job_description_snapshot_id', 'scan_results', type_='foreignkey')
        op.drop_constraint('fk_scan_results_job_description_id', 'scan_results', type_='foreignkey')
        op.create_foreign_key(
            'scan_results_job_description_id_fkey',
            'scan_results',
            'job_descriptions',
            ['job_description_id'],
            ['id'],
            ondelete='CASCADE',
        )
        op.drop_column('scan_results', 'job_description_snapshot_id')

    op.drop_index(op.f('ix_job_descriptions_content_hash'), table_name='job_descriptions')
    op.drop_column('job_descriptions', 'content_hash')

    op.drop_index(op.f('ix_job_description_snapshots_content_hash'), table_name='job_description_snapshots')
    op.drop_index(op.f('ix_job_description_snapshots_owner_id'), table_name='job_description_snapshots')
    op.drop_index(op.f('ix_job_description_snapshots_job_description_id'), table_name='job_description_snapshots')
    op.drop_index(op.f('ix_job_description_snapshots_id'), table_name='job_description_snapshots')
    op.drop_table('job_description_snapshots')
