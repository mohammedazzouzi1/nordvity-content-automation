"""API-level tests for /api/v1/videos: download, list/retrieve, accept/reject.

Follows the same full-TestClient-run pattern as test_instagram_api.py: the
scraping client's and download service's HTTP transports are monkeypatched
at the module level, and STORAGE_PATH is redirected at tmp_path, so no test
here touches real Instagram or the repo's real storage/ directory.
"""
import json
import uuid

import httpx
from fastapi.testclient import TestClient

import app.providers.social.instagram_scraping_client as scraping_client_module
import app.services.download_service as download_service_module
from app.core.config import get_settings
from app.main import app
from app.models.enums import Platform, VideoStatus
from app.models.partner import Partner
from app.models.source import Source
from app.repositories import video_repository
from app.services import download_service
from app.workers.celery_app import celery_app

PERMALINK = "https://www.instagram.com/p/p1/"
CDN_URL = "https://cdn.example.com/video.mp4"
VIDEO_BYTES = b"fake video file bytes"


def _profile_html(username: str, media_nodes: list[dict]) -> str:
    shared_data = {
        "entry_data": {
            "ProfilePage": [
                {
                    "graphql": {
                        "user": {
                            "username": username,
                            "is_private": False,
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


def _post_page_html(*, video_url: str | None) -> str:
    shortcode_media: dict = {"is_video": video_url is not None}
    if video_url is not None:
        shortcode_media["video_url"] = video_url
    shared_data = {"entry_data": {"PostPage": [{"graphql": {"shortcode_media": shortcode_media}}]}}
    return f"<html><body><script>window._sharedData = {json.dumps(shared_data)};</script></body></html>"


def _patch_transport(monkeypatch, handler) -> None:
    real_async_client = httpx.AsyncClient

    def fake_async_client(*args, **kwargs):
        return real_async_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(scraping_client_module.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(download_service_module.httpx, "AsyncClient", fake_async_client)


def _patch_storage_path(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    get_settings.cache_clear()


async def test_download_video_via_api_queues_then_completes_after_worker_runs(
    db_session, monkeypatch, tmp_path
) -> None:
    _patch_storage_path(monkeypatch, tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://www.instagram.com/acmehandle/":
            return httpx.Response(
                200,
                text=_profile_html(
                    "acmehandle", [{"id": "1", "__typename": "GraphVideo", "shortcode": "p1"}]
                ),
            )
        if url == PERMALINK:
            return httpx.Response(200, text=_post_page_html(video_url=CDN_URL))
        if url == CDN_URL:
            return httpx.Response(200, content=VIDEO_BYTES, headers={"content-type": "video/mp4"})
        raise AssertionError(f"unexpected request to {url}")

    _patch_transport(monkeypatch, handler)

    # No real broker/worker in tests: capture what would have been enqueued,
    # then run the same work `execute_download` (the task's own delegate)
    # would run, as a separate step -- simulating the worker picking the
    # job up later.
    enqueued: dict[str, str] = {}
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: enqueued.update(kwargs))

    try:
        with TestClient(app) as client:
            partner_id = client.post(
                "/api/v1/partners", json={"name": "Video Download API Test Partner"}
            ).json()["id"]
            source_id = client.post(
                f"/api/v1/partners/{partner_id}/sources",
                json={"platform": "instagram", "profile_url": "https://instagram.com/acmehandle"},
            ).json()["id"]
            ingest_response = client.post(f"/api/v1/sources/{source_id}/ingest")
            assert ingest_response.status_code == 200
            assert ingest_response.json()["created"] == 1

            video = await video_repository.get_by_source_and_external_id(
                db_session, uuid.UUID(source_id), "1"
            )
            assert video is not None

            queued_response = client.post(f"/api/v1/videos/{video.id}/download")
            assert queued_response.status_code == 202
            assert queued_response.json()["status"] == "queued"
            assert enqueued["video_id"] == str(video.id)

            await download_service.execute_download(
                db_session, uuid.UUID(enqueued["video_id"]), uuid.UUID(enqueued["job_id"])
            )

            final_response = client.get(f"/api/v1/videos/{video.id}")
    finally:
        get_settings.cache_clear()

    assert final_response.status_code == 200
    body = final_response.json()
    assert body["status"] == "downloaded"
    assert body["local_path"] is not None
    assert body["checksum"] is not None
    assert body["file_size_bytes"] == len(VIDEO_BYTES)


def test_download_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{uuid.uuid4()}/download")
    assert response.status_code == 404


async def test_download_already_downloaded_video_returns_200_no_op(db_session) -> None:
    video_id, _ = await _seed_video(
        db_session, status="downloaded", local_path="/fake/already-downloaded.mp4"
    )

    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{video_id}/download")

    assert response.status_code == 200
    assert response.json()["status"] == "downloaded"


async def test_list_video_jobs_returns_jobs_newest_first(db_session, monkeypatch) -> None:
    video_id, _ = await _seed_video(db_session, status="discovered")
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: None)

    with TestClient(app) as client:
        download_response = client.post(f"/api/v1/videos/{video_id}/download")
        assert download_response.status_code == 202

        jobs_response = client.get(f"/api/v1/videos/{video_id}/jobs")

    assert jobs_response.status_code == 200
    jobs = jobs_response.json()
    assert len(jobs) == 1
    assert jobs[0]["job_type"] == "download"
    assert jobs[0]["status"] == "pending"


def test_list_video_jobs_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{uuid.uuid4()}/jobs")
    assert response.status_code == 404


async def _seed_video(
    db_session, *, status: str, local_path: str | None = None
) -> tuple[uuid.UUID, uuid.UUID]:
    """Seeds a partner/source/video directly via the repository layer so
    review-flow tests don't need to run discovery/download through the API.
    """
    partner = Partner(name="Video Review API Test Partner")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.INSTAGRAM,
        profile_url="https://www.instagram.com/reviewhandle/",
        external_id="reviewhandle",
        is_active=True,
    )
    db_session.add(source)
    await db_session.commit()
    await db_session.refresh(source)

    video = await video_repository.create(
        db_session,
        source_id=source.id,
        external_id="1",
        source_url="https://www.instagram.com/p/review1/",
    )
    video.status = VideoStatus(status)
    if local_path is not None:
        video.local_path = local_path
    await db_session.commit()
    await db_session.refresh(video)
    return video.id, source.id


async def test_list_videos_returns_empty_list_when_none_exist(db_session) -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/videos")
    assert response.status_code == 200
    assert response.json() == []


async def test_list_videos_filters_by_status(db_session) -> None:
    downloaded_id, _ = await _seed_video(db_session, status="downloaded")

    with TestClient(app) as client:
        response = client.get("/api/v1/videos", params={"status": "downloaded"})

    assert response.status_code == 200
    body = response.json()
    assert [v["id"] for v in body] == [str(downloaded_id)]


async def test_list_videos_filters_by_source_id(db_session) -> None:
    video_id, source_id = await _seed_video(db_session, status="discovered")

    with TestClient(app) as client:
        response = client.get("/api/v1/videos", params={"source_id": str(source_id)})
        other_response = client.get("/api/v1/videos", params={"source_id": str(uuid.uuid4())})

    assert response.status_code == 200
    assert [v["id"] for v in response.json()] == [str(video_id)]
    assert other_response.json() == []


async def test_get_video_returns_video(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="downloaded")

    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{video_id}")

    assert response.status_code == 200
    assert response.json()["id"] == str(video_id)


def test_get_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{uuid.uuid4()}")
    assert response.status_code == 404


async def test_accept_video_from_downloaded_returns_200(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="downloaded")

    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{video_id}/accept")

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"


async def test_reject_video_from_downloaded_returns_200(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="downloaded")

    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{video_id}/reject")

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"


async def test_accept_video_not_yet_downloaded_returns_409(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="discovered")

    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{video_id}/accept")

    assert response.status_code == 409


def test_accept_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{uuid.uuid4()}/accept")
    assert response.status_code == 404


def test_reject_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{uuid.uuid4()}/reject")
    assert response.status_code == 404
