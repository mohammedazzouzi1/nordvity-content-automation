"""add processing_jobs active filter unique index

Revision ID: c95e823516b6
Revises: a26522c0d105
Create Date: 2026-08-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c95e823516b6'
down_revision: Union[str, None] = 'a26522c0d105'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres partial unique index: at most one PENDING/RUNNING FILTER
    # ProcessingJob per video at a time. Closes, at the DB level, the
    # check-then-act race in ai_filter_service.enqueue_ai_filter's
    # get_active_for_video-then-create sequence -- same reasoning and
    # pattern as e8a53288dc4a for ingestion_jobs.
    #
    # Deliberately scoped to job_type = 'filter' only (not every
    # ProcessingJob), rather than a general (video_id, job_type) index:
    # download_service.enqueue_download has no equivalent IntegrityError
    # handling today (M8 accepted the app-level video-status check as
    # "good enough", documented in CLAUDE.md), so a general index would
    # make a genuine concurrent double-download request 500 instead of
    # its current clean behavior -- an unrelated regression this
    # migration must not cause.
    op.create_index(
        'uq_processing_jobs_video_id_active_filter',
        'processing_jobs',
        ['video_id'],
        unique=True,
        postgresql_where=sa.text("job_type = 'filter' AND status IN ('pending', 'running')"),
    )


def downgrade() -> None:
    op.drop_index('uq_processing_jobs_video_id_active_filter', table_name='processing_jobs')
