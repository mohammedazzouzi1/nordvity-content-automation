"""add ai video statuses

Revision ID: ac8bd8011595
Revises: e8a53288dc4a
Create Date: 2026-08-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ac8bd8011595'
down_revision: Union[str, None] = 'e8a53288dc4a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_VALUES = (
    'discovered', 'queued', 'downloading', 'downloaded',
    'accepted', 'rejected', 'processing', 'processed', 'failed',
)
NEW_VALUES = (
    'discovered', 'queued', 'downloading', 'downloaded',
    'ai_approved', 'ai_rejected', 'ai_review_required', 'ai_failed',
    'accepted', 'rejected', 'processing', 'processed', 'failed',
)


def upgrade() -> None:
    # Kept as its own migration (not combined with the ai_evaluations table
    # in a35_add_ai_evaluations) -- mixing ALTER TYPE ... ADD VALUE with a
    # CREATE TYPE/CREATE TABLE in the same transaction caused Postgres to
    # report the new type as already existing on the very next statement
    # (a real, reproducible failure against Postgres 16, not a hypothetical);
    # splitting them one-concern-per-migration, same as ce09941570ff, avoids
    # it entirely.
    op.execute("ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'ai_approved' AFTER 'downloaded'")
    op.execute("ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'ai_rejected' AFTER 'ai_approved'")
    op.execute("ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'ai_review_required' AFTER 'ai_rejected'")
    op.execute("ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'ai_failed' AFTER 'ai_review_required'")


def downgrade() -> None:
    # Postgres has no native DROP VALUE for enums, so downgrading means
    # swapping in a fresh enum type built from the original value set.
    # Fails if any row currently holds one of the four AI_* statuses --
    # expected/acceptable for a destructive downgrade (same pattern as
    # ce09941570ff).
    old_enum = sa.Enum(*OLD_VALUES, name='video_status_old')
    bind = op.get_bind()
    old_enum.create(bind, checkfirst=True)
    op.execute("ALTER TABLE videos ALTER COLUMN status DROP DEFAULT")
    op.execute(
        "ALTER TABLE videos ALTER COLUMN status TYPE video_status_old "
        "USING status::text::video_status_old"
    )
    sa.Enum(name='video_status').drop(bind, checkfirst=True)
    op.execute("ALTER TYPE video_status_old RENAME TO video_status")
    op.execute("ALTER TABLE videos ALTER COLUMN status SET DEFAULT 'discovered'")
