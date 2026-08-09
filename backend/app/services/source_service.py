"""Business logic for Sources: URL validation, CRUD, activation.

Source-URL validation goes through the provider layer (`API -> service ->
provider -> repository`) rather than calling `url_normalization` directly,
so a future platform that needs custom validation beyond URL shape can
override `SocialProvider.validate_source` without touching this module.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Platform
from app.models.source import Source
from app.providers.social.base import UnsupportedPlatformError
from app.providers.social.registry import get_provider
from app.repositories import partner_repository, source_repository
from app.schemas.source import SourceCreate, SourceUpdate
from app.services.url_normalization import InvalidSourceURLError, NormalizedSourceURL


async def create_source_for_partner(
    db: AsyncSession, partner_id: uuid.UUID, data: SourceCreate
) -> Source:
    await _get_partner_or_404(db, partner_id)
    normalized = _validate_platform_url(data.platform, data.profile_url)
    return await source_repository.create(
        db,
        partner_id=partner_id,
        platform=data.platform,
        profile_url=normalized.normalized_url,
        external_id=data.external_id or normalized.external_id,
    )


async def list_sources_for_partner(db: AsyncSession, partner_id: uuid.UUID) -> list[Source]:
    await _get_partner_or_404(db, partner_id)
    return await source_repository.list_by_partner(db, partner_id)


async def get_source_or_404(db: AsyncSession, source_id: uuid.UUID) -> Source:
    source = await source_repository.get_by_id(db, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return source


async def update_source(
    db: AsyncSession, source_id: uuid.UUID, data: SourceUpdate
) -> Source:
    source = await get_source_or_404(db, source_id)

    profile_url = source.profile_url
    external_id = source.external_id
    if data.profile_url is not None:
        normalized = _validate_platform_url(source.platform, data.profile_url)
        profile_url = normalized.normalized_url
        external_id = normalized.external_id
    if data.external_id is not None:
        external_id = data.external_id

    is_active = source.is_active if data.is_active is None else data.is_active

    return await source_repository.update(
        db,
        source,
        profile_url=profile_url,
        external_id=external_id,
        is_active=is_active,
    )


async def _get_partner_or_404(db: AsyncSession, partner_id: uuid.UUID) -> None:
    partner = await partner_repository.get_by_id(db, partner_id)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found")


def _validate_platform_url(platform: Platform, profile_url: str) -> NormalizedSourceURL:
    try:
        provider = get_provider(platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    try:
        return provider.validate_source(profile_url)
    except InvalidSourceURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
