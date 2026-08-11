"""add ai_evaluations table

Revision ID: a26522c0d105
Revises: ac8bd8011595
Create Date: 2026-08-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a26522c0d105'
down_revision: Union[str, None] = 'ac8bd8011595'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Inlined directly in the column def (not pre-created via
    # `.create(checkfirst=True)`) -- mirrors 716d527fc208's original
    # core-schema migration exactly, which lets `create_table` create the
    # enum type itself. Calling `.create(checkfirst=True)` separately first
    # was tried and reproducibly failed: Postgres reported the type as
    # already existing on the immediately-following CREATE TYPE statement,
    # even against a freshly-verified-empty database.
    op.create_table(
        'ai_evaluations',
        sa.Column('video_id', sa.UUID(), nullable=False),
        sa.Column(
            'decision',
            sa.Enum('approved', 'rejected', 'review_required', 'failed', name='ai_decision'),
            nullable=False,
        ),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('relevance_score', sa.Float(), nullable=True),
        sa.Column('quality_score', sa.Float(), nullable=True),
        sa.Column('brand_suitability_score', sa.Float(), nullable=True),
        sa.Column('content_suitability_score', sa.Float(), nullable=True),
        sa.Column('reasoning', sa.Text(), nullable=True),
        sa.Column('provider', sa.String(length=64), nullable=False),
        sa.Column('model', sa.String(length=128), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['video_id'], ['videos.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_ai_evaluations_video_id'), 'ai_evaluations', ['video_id'], unique=False)
    op.create_index(op.f('ix_ai_evaluations_decision'), 'ai_evaluations', ['decision'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_ai_evaluations_decision'), table_name='ai_evaluations')
    op.drop_index(op.f('ix_ai_evaluations_video_id'), table_name='ai_evaluations')
    op.drop_table('ai_evaluations')
    sa.Enum(name='ai_decision').drop(op.get_bind(), checkfirst=True)
