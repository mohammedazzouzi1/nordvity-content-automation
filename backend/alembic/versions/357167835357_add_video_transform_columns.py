"""add video transform columns

Revision ID: 357167835357
Revises: c95e823516b6
Create Date: 2026-08-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '357167835357'
down_revision: Union[str, None] = 'c95e823516b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Mirrors the existing local_path/checksum/file_size_bytes trio
    # exactly, for the transformed output -- the original download is
    # never overwritten (transform_service writes to a new path), so both
    # sets of columns coexist on the same row. No VideoStatus/
    # ProcessingJobType change needed: PROCESSING/PROCESSED and
    # ProcessingJobType.TRANSFORM already existed, unused, in the
    # original schema -- exactly the reserved contract for this stage.
    op.add_column('videos', sa.Column('transformed_path', sa.String(length=1024), nullable=True))
    op.add_column('videos', sa.Column('transformed_checksum', sa.String(length=128), nullable=True))
    op.add_column('videos', sa.Column('transformed_file_size_bytes', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column('videos', 'transformed_file_size_bytes')
    op.drop_column('videos', 'transformed_checksum')
    op.drop_column('videos', 'transformed_path')
