"""Orchestrates discovering and persisting videos for a Source.

Flow: load Source -> resolve provider -> validate source is active ->
discover videos via the provider -> deduplicate against existing Video rows
(source_id + external_id) -> persist new videos -> return a summary.

Kept entirely out of the API layer so routes stay thin:
request -> service -> provider -> repository -> response.
"""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.social.base import (
    DiscoveredVideo,
    ProviderAccountIneligibleError,
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderDataError,
    ProviderError,
    ProviderNotImplementedError,
    ProviderUnavailableError,
    SocialProvider,
)
from app.providers.social.registry import get_provider
from app.repositories import source_repository, video_repository
from app.schemas.ingestion import IngestionSummary


async def ingest_source(
    db: AsyncSession,
    source_id: uuid.UUID,
    *,
    provider: SocialProvider | None = None,
) -> IngestionSummary:
    source = await source_repository.get_by_id(db, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    if not source.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Source is not active"
        )

    active_provider = provider or get_provider(source.platform)
    discovered_videos = await _discover(active_provider, source)

    created = 0
    duplicates = 0
    failed = 0

    for discovered in discovered_videos:
        if not _is_valid(discovered):
            failed += 1
            continue

        existing = await video_repository.get_by_source_and_external_id(
            db, source.id, discovered.external_id
        )
        if existing is not None:
            duplicates += 1
            continue

        try:
            await video_repository.create(
                db,
                source_id=source.id,
                external_id=discovered.external_id,
                source_url=discovered.source_url,
                caption=discovered.caption,
                published_at=discovered.published_at,
            )
            created += 1
        except IntegrityError:
            # Same video discovered concurrently by another request; the
            # database's unique constraint is the final word here.
            await db.rollback()
            duplicates += 1

    return IngestionSummary(
        source_id=source.id,
        discovered=len(discovered_videos),
        created=created,
        duplicates=duplicates,
        failed=failed,
    )


async def _discover(provider: SocialProvider, source) -> list[DiscoveredVideo]:
    try:
        return await provider.discover_videos(source)
    except ProviderNotImplementedError as exc:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)
        ) from exc
    except ProviderAccountIneligibleError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except ProviderConfigurationError as exc:
        # Our own credentials/config are missing — a deployment problem,
        # not something the caller can fix by retrying or changing input.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    except ProviderAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ProviderDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc


def _is_valid(discovered: DiscoveredVideo) -> bool:
    return bool(discovered.external_id) and bool(discovered.source_url)
