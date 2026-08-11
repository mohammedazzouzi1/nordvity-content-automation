"""add ingestion_jobs active unique index

Revision ID: e8a53288dc4a
Revises: 666f9ec742c0
Create Date: 2026-08-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e8a53288dc4a'
down_revision: Union[str, None] = '666f9ec742c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres partial unique index: at most one PENDING/RUNNING
    # IngestionJob per source at a time. Closes, at the DB level, the
    # check-then-act race in ingestion_service.enqueue_ingestion's
    # get_active_for_source-then-create sequence -- the app-level check
    # remains a fast-path optimization, this index is the actual
    # correctness guarantee under concurrency. A plain UniqueConstraint
    # can't express the WHERE clause, so this must be a partial index.
    op.create_index(
        'uq_ingestion_jobs_source_id_active',
        'ingestion_jobs',
        ['source_id'],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )


def downgrade() -> None:
    op.drop_index('uq_ingestion_jobs_source_id_active', table_name='ingestion_jobs')
