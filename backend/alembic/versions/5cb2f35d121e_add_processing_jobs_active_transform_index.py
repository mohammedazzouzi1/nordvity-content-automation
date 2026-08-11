"""add processing_jobs active transform unique index

Revision ID: 5cb2f35d121e
Revises: 357167835357
Create Date: 2026-08-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5cb2f35d121e'
down_revision: Union[str, None] = '357167835357'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # At most one PENDING/RUNNING TRANSFORM ProcessingJob per video at a
    # time -- same reasoning and pattern as c95e823516b6 for job_type =
    # 'filter'. Kept as its own index (not folded into a general
    # (video_id, job_type) index) for the same reason: DOWNLOAD has no
    # equivalent IntegrityError handling, so a general index would turn a
    # genuine concurrent double-download request into an unrelated 500.
    op.create_index(
        'uq_processing_jobs_video_id_active_transform',
        'processing_jobs',
        ['video_id'],
        unique=True,
        postgresql_where=sa.text("job_type = 'transform' AND status IN ('pending', 'running')"),
    )


def downgrade() -> None:
    op.drop_index('uq_processing_jobs_video_id_active_transform', table_name='processing_jobs')
