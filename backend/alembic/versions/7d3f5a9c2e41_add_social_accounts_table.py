"""add social_accounts table

Revision ID: 7d3f5a9c2e41
Revises: 5cb2f35d121e
Create Date: 2026-08-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '7d3f5a9c2e41'
down_revision: Union[str, None] = '5cb2f35d121e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'social_accounts',
        sa.Column('partner_id', sa.UUID(), nullable=False),
        sa.Column(
            'platform',
            # create_type=False: the `platform` enum type already exists,
            # created by the original core-schema migration (716d527fc208)
            # for sources/publications -- same reasoning as
            # 666f9ec742c0's reuse of processing_job_status.
            postgresql.ENUM('instagram', 'tiktok', 'facebook', name='platform', create_type=False),
            nullable=False,
        ),
        sa.Column('external_account_id', sa.String(length=255), nullable=False),
        sa.Column('username', sa.String(length=255), nullable=True),
        sa.Column('display_name', sa.String(length=255), nullable=True),
        sa.Column('access_token_encrypted', sa.Text(), nullable=False),
        sa.Column('refresh_token_encrypted', sa.Text(), nullable=True),
        sa.Column('token_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('scopes', sa.Text(), nullable=True),
        sa.Column(
            'status',
            sa.Enum('connected', 'expired', 'error', 'disconnected', name='social_account_status'),
            server_default='connected', nullable=False,
        ),
        sa.Column('last_verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['partner_id'], ['partners.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'partner_id', 'platform', 'external_account_id',
            name='uq_social_accounts_partner_platform_external_id',
        ),
    )
    op.create_index(op.f('ix_social_accounts_partner_id'), 'social_accounts', ['partner_id'], unique=False)
    op.create_index(op.f('ix_social_accounts_platform'), 'social_accounts', ['platform'], unique=False)
    op.create_index(op.f('ix_social_accounts_status'), 'social_accounts', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_social_accounts_status'), table_name='social_accounts')
    op.drop_index(op.f('ix_social_accounts_platform'), table_name='social_accounts')
    op.drop_index(op.f('ix_social_accounts_partner_id'), table_name='social_accounts')
    op.drop_table('social_accounts')
    sa.Enum(name='social_account_status').drop(op.get_bind(), checkfirst=True)
