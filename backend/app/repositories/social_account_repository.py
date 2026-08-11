"""Data-access functions for SocialAccount.

The only module allowed to call app.core.crypto.encrypt_secret/
decrypt_secret for social_accounts rows -- every other layer (schemas,
API routes, the dashboard) must only ever see SocialAccountRead, which
has no token fields at all. `get_decrypted_access_token`/
`get_decrypted_refresh_token` exist solely for the publishing pipeline
(app/services/publishing_service.py, not yet implemented) to hand a
provider a live token immediately before an outbound API call -- never to
surface a token anywhere else.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.models.enums import Platform, SocialAccountStatus
from app.models.social_account import SocialAccount


async def create(
    db: AsyncSession,
    *,
    partner_id: uuid.UUID,
    platform: Platform,
    external_account_id: str,
    access_token: str,
    refresh_token: str | None,
    token_expires_at: datetime | None,
    scopes: str | None,
    username: str | None = None,
    display_name: str | None = None,
) -> SocialAccount:
    account = SocialAccount(
        partner_id=partner_id,
        platform=platform,
        external_account_id=external_account_id,
        username=username,
        display_name=display_name,
        access_token_encrypted=encrypt_secret(access_token),
        refresh_token_encrypted=encrypt_secret(refresh_token) if refresh_token else None,
        token_expires_at=token_expires_at,
        scopes=scopes,
        status=SocialAccountStatus.CONNECTED,
    )
    db.add(account)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise
    await db.refresh(account)
    return account


async def get_by_id(db: AsyncSession, account_id: uuid.UUID) -> SocialAccount | None:
    return await db.get(SocialAccount, account_id)


async def get_by_platform_and_external_id(
    db: AsyncSession, partner_id: uuid.UUID, platform: Platform, external_account_id: str
) -> SocialAccount | None:
    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.partner_id == partner_id,
            SocialAccount.platform == platform,
            SocialAccount.external_account_id == external_account_id,
        )
    )
    return result.scalar_one_or_none()


async def list_by_partner(db: AsyncSession, partner_id: uuid.UUID) -> list[SocialAccount]:
    result = await db.execute(
        select(SocialAccount)
        .where(SocialAccount.partner_id == partner_id)
        .order_by(SocialAccount.created_at)
    )
    return list(result.scalars().all())


def get_decrypted_access_token(account: SocialAccount) -> str:
    return decrypt_secret(account.access_token_encrypted)


def get_decrypted_refresh_token(account: SocialAccount) -> str | None:
    if account.refresh_token_encrypted is None:
        return None
    return decrypt_secret(account.refresh_token_encrypted)


async def update_tokens(
    db: AsyncSession,
    account: SocialAccount,
    *,
    access_token: str,
    refresh_token: str | None,
    token_expires_at: datetime | None,
    scopes: str | None = None,
) -> SocialAccount:
    """Called after a successful reconnect or refresh_token cycle --
    clears any prior ERROR/EXPIRED status back to CONNECTED, since a
    fresh token is now on file."""
    account.access_token_encrypted = encrypt_secret(access_token)
    if refresh_token is not None:
        account.refresh_token_encrypted = encrypt_secret(refresh_token)
    account.token_expires_at = token_expires_at
    if scopes is not None:
        account.scopes = scopes
    account.status = SocialAccountStatus.CONNECTED
    account.error_message = None
    account.last_verified_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(account)
    return account


async def mark_verified(db: AsyncSession, account: SocialAccount, *, verified_at: datetime) -> SocialAccount:
    account.status = SocialAccountStatus.CONNECTED
    account.error_message = None
    account.last_verified_at = verified_at
    await db.commit()
    await db.refresh(account)
    return account


async def mark_status(
    db: AsyncSession,
    account: SocialAccount,
    *,
    status: SocialAccountStatus,
    error_message: str | None,
) -> SocialAccount:
    account.status = status
    account.error_message = error_message
    await db.commit()
    await db.refresh(account)
    return account
