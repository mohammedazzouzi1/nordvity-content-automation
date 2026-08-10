"""add video review statuses

Revision ID: ce09941570ff
Revises: 716d527fc208
Create Date: 2026-08-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ce09941570ff'
down_revision: Union[str, None] = '716d527fc208'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_VALUES = ('discovered', 'queued', 'downloading', 'downloaded', 'processing', 'processed', 'failed')
NEW_VALUES = ('discovered', 'queued', 'downloading', 'downloaded', 'accepted', 'rejected', 'processing', 'processed', 'failed')


def upgrade() -> None:
    # Postgres has no "ALTER TYPE ... ADD VALUE ... IF NOT EXISTS" support
    # before 9.6, but we're on a modern Postgres; ADD VALUE is safe inside
    # a transaction as long as the new value isn't used in the same
    # transaction (it isn't here).
    op.execute("ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'accepted' AFTER 'downloaded'")
    op.execute("ALTER TYPE video_status ADD VALUE IF NOT EXISTS 'rejected' AFTER 'accepted'")


def downgrade() -> None:
    # Postgres has no native DROP VALUE for enums, so downgrading means
    # swapping in a fresh enum type built from the original value set.
    # This fails if any row currently holds 'accepted'/'rejected' -
    # expected/acceptable for a destructive downgrade.
    old_enum = sa.Enum(*OLD_VALUES, name='video_status_old')
    bind = op.get_bind()
    old_enum.create(bind, checkfirst=True)
    # The column's server_default is tied to the current enum type and
    # can't be auto-cast to the new one, so it has to be dropped and
    # re-applied around the type swap.
    op.execute("ALTER TABLE videos ALTER COLUMN status DROP DEFAULT")
    op.execute(
        "ALTER TABLE videos ALTER COLUMN status TYPE video_status_old "
        "USING status::text::video_status_old"
    )
    sa.Enum(name='video_status').drop(bind, checkfirst=True)
    op.execute("ALTER TYPE video_status_old RENAME TO video_status")
    op.execute("ALTER TABLE videos ALTER COLUMN status SET DEFAULT 'discovered'")
