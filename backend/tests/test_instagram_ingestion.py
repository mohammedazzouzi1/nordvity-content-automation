"""End-to-end ingestion tests using the real InstagramProvider (with its
HTTP client mocked) run through the real ingestion_service — verifying
discovery, deduplication/idempotency, and error propagation all the way
from a mocked scraped Instagram profile page to persisted Video rows.

Also covers that ingestion only ever scrapes the single, explicitly
configured Source account — never any other account, hashtag, or
"suggested" content.
"""
import json

import httpx
import pytest
from fastapi import HTTPException

from app.models.enums import Platform
from app.models.ingestion_job import IngestionJob
from app.models.partner import Partner
from app.models.source import Source
from app.providers.social.instagram import InstagramProvider
from app.providers.social.instagram_scraping_client import InstagramScrapingClient
from app.repositories import ingestion_job_repository, video_repository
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


async def _make_job(db_session, source_id) -> IngestionJob:
    return await ingestion_job_repository.create(db_session, source_id=source_id)


def _instagram_provider(handler) -> InstagramProvider:
    client = InstagramScrapingClient(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    return InstagramProvider(client=client)


def _profile_html(username: str, media_nodes: list[dict], *, is_private: bool = False) -> str:
    shared_data = {
        "entry_data": {
            "ProfilePage": [
                {
                    "graphql": {
                        "user": {
                            "username": username,
                            "is_private": is_private,
                            "edge_owner_to_timeline_media": {
                                "edges": [{"node": node} for node in media_nodes]
                            },
                        }
                    }
                }
            ]
        }
    }
    return f"<html><body><script>window._sharedData = {json.dumps(shared_data)};</script></body></html>"


def _profile_response(username: str, media_nodes: list[dict], **kwargs) -> httpx.Response:
    return httpx.Response(200, text=_profile_html(username, media_nodes, **kwargs))


async def test_ingestion_creates_videos_from_instagram_discovery(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response(
            "acmehandle",
            [
                {"id": "1", "__typename": "GraphVideo", "shortcode": "p1", "edge_media_to_caption": {"edges": [{"node": {"text": "a"}}]}},
                {"id": "2", "__typename": "GraphVideo", "shortcode": "p2", "edge_media_to_caption": {"edges": [{"node": {"text": "b"}}]}},
                {"id": "3", "__typename": "GraphImage", "shortcode": "p3"},
            ],
        )

    job = await _make_job(db_session, source.id)
    summary = await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=_instagram_provider(handler)
    )

    assert summary.discovered == 2
    assert summary.created == 2
    assert summary.duplicates == 0
    assert summary.failed == 0


async def test_ingestion_only_scrapes_the_configured_source_account(db_session):
    """No random/hashtag/suggested-account discovery: the request is always
    for exactly the username on the Source, and nothing else."""
    source = await _make_instagram_source(db_session, external_id="onlythisaccount")
    requested_paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_paths.append(request.url.path)
        return _profile_response("onlythisaccount", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}])

    job = await _make_job(db_session, source.id)
    await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=_instagram_provider(handler)
    )

    assert requested_paths == ["/onlythisaccount/"]


async def test_repeated_ingestion_is_idempotent(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response("acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}])

    job1 = await _make_job(db_session, source.id)
    first = await ingestion_service.execute_ingestion(
        db_session, source.id, job1.id, provider=_instagram_provider(handler)
    )
    job2 = await _make_job(db_session, source.id)
    second = await ingestion_service.execute_ingestion(
        db_session, source.id, job2.id, provider=_instagram_provider(handler)
    )

    assert first.created == 1
    assert second.created == 0
    assert second.duplicates == 1

    video = await video_repository.get_by_source_and_external_id(db_session, source.id, "1")
    assert video is not None


async def test_malformed_video_items_counted_as_failed(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response(
            "acmehandle",
            [
                {"id": "1", "__typename": "GraphVideo", "shortcode": "p1"},
                {"__typename": "GraphVideo", "shortcode": "p2"},  # missing id
                {"id": "3", "__typename": "GraphVideo"},  # missing shortcode
            ],
        )

    job = await _make_job(db_session, source.id)
    summary = await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=_instagram_provider(handler)
    )

    assert summary.discovered == 3
    assert summary.created == 1
    assert summary.failed == 2


async def test_account_ineligible_propagates_as_422(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response("acmehandle", [], is_private=True)

    job = await _make_job(db_session, source.id)
    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(
            db_session, source.id, job.id, provider=_instagram_provider(handler)
        )
    assert exc_info.value.status_code == 422


async def test_scraper_network_failure_propagates_as_503(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    job = await _make_job(db_session, source.id)
    with pytest.raises(HTTPException) as exc_info:
        await ingestion_service.execute_ingestion(
            db_session, source.id, job.id, provider=_instagram_provider(handler)
        )
    assert exc_info.value.status_code == 503


async def test_default_provider_uses_scraping_without_requiring_credentials(db_session, monkeypatch):
    """Going through the real registry (no provider override) must use the
    scraping client by default and must not require any Instagram API
    credentials — but must still never touch the real network in tests."""
    import app.providers.social.instagram_scraping_client as scraping_client_module

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response("acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}])

    real_async_client = httpx.AsyncClient

    def fake_async_client(*args, **kwargs):
        return real_async_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(scraping_client_module.httpx, "AsyncClient", fake_async_client)

    source = await _make_instagram_source(db_session)
    job = await _make_job(db_session, source.id)
    summary = await ingestion_service.execute_ingestion(db_session, source.id, job.id)

    assert summary.created == 1


async def test_ingestion_summary_matches_response_schema(db_session):
    source = await _make_instagram_source(db_session)

    def handler(request: httpx.Request) -> httpx.Response:
        return _profile_response("acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}])

    job = await _make_job(db_session, source.id)
    summary = await ingestion_service.execute_ingestion(
        db_session, source.id, job.id, provider=_instagram_provider(handler)
    )

    payload = summary.model_dump(mode="json")
    assert set(payload.keys()) == {"source_id", "discovered", "created", "duplicates", "failed"}
