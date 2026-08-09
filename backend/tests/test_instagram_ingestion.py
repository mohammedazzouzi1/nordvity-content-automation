"""End-to-end ingestion tests using the real InstagramProvider (with its
HTTP client mocked) run through the real ingestion_service — verifying
discovery, deduplication/idempotency, and error propagation all the way
from a mocked Instagram response to persisted Video rows.

Also covers the POST /api/v1/sources/{id}/ingest API path with the
Instagram provider substituted via dependency injection at the service
layer (the API itself is exercised through test_sources_api.py-style
TestClient calls; here we go through ingestion_service directly, which is
what the route calls).
"""
import httpx
import pytest
from fastapi import HTTPException

from app.models.enums import Platform
from app.models.partner import Partner
from app.models.source import Source
from app.providers.social.instagram import InstagramProvider
from app.providers.social.instagram_client import InstagramClient
from app.repositories import video_repository
from app.services import ingestion_service


async def _make_instagram_source(db_session, external_id: str = "acmehandle") -> Source:
    partner = Partner(name="Instagram Ingestion Test Partner")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.INSTAGRAM,
        profile_url=f"https://www.instagram.com/{external_id}/",
        external_id=external_id,
        is_active=True,
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)
    return source


def _instagram_provider(handler) -> InstagramProvider:
    client = InstagramClient(
        access_token="tok",
        business_account_id="biz-123",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return InstagramProvider(client=client)


def _media_response(items: list[dict]) -> httpx.Response:
    return httpx.Response(
        200, json={"business_discovery": {"media": {"data": items, "paging": {}}}}
    )


async def test_ingestion_creates_videos_from_instagram_discovery(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response(
            [
                {"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/", "caption": "a"},
                {"id": "2", "media_type": "VIDEO", "permalink": "https://ig/p/2/", "caption": "b"},
                {"id": "3", "media_type": "IMAGE", "permalink": "https://ig/p/3/"},
            ]
        )

    summary = await ingestion_service.ingest_source(
        db_session, source.id, provider=_instagram_provider(handler)
    )

    assert summary.discovered == 2
    assert summary.created == 2
    assert summary.duplicates == 0
    assert summary.failed == 0


async def test_repeated_ingestion_is_idempotent(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response(
            [{"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/"}]
        )

    first = await ingestion_service.ingest_source(
        db_session, source.id, provider=_instagram_provider(handler)
    )
    second = await ingestion_service.ingest_source(
        db_session, source.id, provider=_instagram_provider(handler)
    )

    assert first.created == 1
    assert second.created == 0
    assert second.duplicates == 1

    video = await video_repository.get_by_source_and_external_id(db_session, source.id, "1")
    assert video is not None


async def test_malformed_video_items_counted_as_failed(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response(
            [
                {"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/"},
                {"media_type": "VIDEO", "permalink": "https://ig/p/2/"},  # missing id
                {"id": "3", "media_type": "VIDEO"},  # missing permalink
            ]
        )

    summary = await ingestion_service.ingest_source(
        db_session, source.id, provider=_instagram_provider(handler)
    )

    assert summary.discovered == 3
    assert summary.created == 1
    assert summary.failed == 2


async def test_account_ineligible_propagates_as_422(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.ingest_source(
            db_session, source.id, provider=_instagram_provider(handler)
        )
    assert exc_info.value.status_code == 422


async def test_missing_credentials_propagates_as_500(db_session):
    source = await _make_instagram_source(db_session)

    with pytest.raises(HTTPException) as exc_info:
        # No provider override -> goes through the real registry, which
        # builds InstagramClient from (empty, in tests) settings.
        await ingestion_service.ingest_source(db_session, source.id)
    assert exc_info.value.status_code == 500


async def test_ingestion_summary_matches_response_schema(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _media_response([{"id": "1", "media_type": "VIDEO", "permalink": "https://ig/p/1/"}])

    summary = await ingestion_service.ingest_source(
        db_session, source.id, provider=_instagram_provider(handler)
    )

    payload = summary.model_dump(mode="json")
    assert set(payload.keys()) == {"source_id", "discovered", "created", "duplicates", "failed"}
