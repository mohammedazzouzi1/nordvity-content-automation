"""add ingestion_jobs table

Revision ID: 666f9ec742c0
Revises: ce09941570ff
Create Date: 2026-08-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '666f9ec742c0'
down_revision: Union[str, None] = 'ce09941570ff'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ingestion_jobs',
        sa.Column('source_id', sa.UUID(), nullable=False),
        sa.Column(
            'status',
            # create_type=False: this enum type already exists, created by
            # the original processing_jobs table (716d527fc208) -- without
            # this flag Alembic would try to CREATE TYPE again and fail
            # with "type already exists".
            postgresql.ENUM(
                'pending', 'running', 'completed', 'failed',
                name='processing_job_status', create_type=False,
            ),
            server_default='pending', nullable=False,
        ),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('discovered_count', sa.Integer(), nullable=True),
        sa.Column('created_count', sa.Integer(), nullable=True),
        sa.Column('duplicate_count', sa.Integer(), nullable=True),
        sa.Column('failed_count', sa.Integer(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_ingestion_jobs_source_id'), 'ingestion_jobs', ['source_id'], unique=False)
    op.create_index(op.f('ix_ingestion_jobs_status'), 'ingestion_jobs', ['status'], unique=False)


def downgrade() -> None:
    # Only drops the table -- the processing_job_status enum type is owned
    # by the original 716d527fc208 migration (created for processing_jobs),
    # not this one, so it must not be dropped here.
    op.drop_index(op.f('ix_ingestion_jobs_status'), table_name='ingestion_jobs')
    op.drop_index(op.f('ix_ingestion_jobs_source_id'), table_name='ingestion_jobs')
    op.drop_table('ingestion_jobs')
