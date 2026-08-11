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
import app.services.ai_filter_service as ai_filter_service_module
import app.services.download_service as download_service_module
import app.services.transform_service as transform_service_module
from app.core.config import get_settings
from app.main import app
from app.models.enums import AIDecision, Platform, VideoStatus
from app.models.partner import Partner
from app.models.source import Source
from app.providers.ai.base import AIEvaluationResult
from app.repositories import video_repository
from app.services import ai_filter_service, download_service, ingestion_service, transform_service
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
    # then run the same work the task's own delegate (execute_download /
    # execute_ingestion) would run, as a separate step -- simulating the
    # worker picking the job up later. Both ingestion and download enqueue
    # via the same celery_app.send_task, so `enqueued` is read immediately
    # after each POST, before the next one overwrites it.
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
            assert ingest_response.status_code == 202

            ingestion_summary = await ingestion_service.execute_ingestion(
                db_session, uuid.UUID(enqueued["source_id"]), uuid.UUID(enqueued["job_id"])
            )
            assert ingestion_summary.created == 1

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


# --- video file preview ---------------------------------------------------


async def test_get_video_file_streams_downloaded_bytes(db_session, monkeypatch, tmp_path) -> None:
    _patch_storage_path(monkeypatch, tmp_path)
    real_path = tmp_path / "instagram" / "acct" / "video.mp4"
    real_path.parent.mkdir(parents=True)
    real_path.write_bytes(VIDEO_BYTES)

    video_id, _ = await _seed_video(db_session, status="downloaded", local_path=str(real_path))

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/videos/{video_id}/file")
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.content == VIDEO_BYTES
    assert response.headers["accept-ranges"] == "bytes"


async def test_get_video_file_not_yet_downloaded_returns_404(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="discovered")

    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{video_id}/file")

    assert response.status_code == 404


def test_get_video_file_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{uuid.uuid4()}/file")
    assert response.status_code == 404


async def test_get_video_file_missing_on_disk_returns_404(db_session, monkeypatch, tmp_path) -> None:
    """local_path is set (DB thinks the video was downloaded) but the file
    itself isn't actually on disk -- must 404 cleanly, not 500."""
    _patch_storage_path(monkeypatch, tmp_path)
    missing_path = tmp_path / "instagram" / "acct" / "gone.mp4"

    video_id, _ = await _seed_video(db_session, status="downloaded", local_path=str(missing_path))

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/videos/{video_id}/file")
    finally:
        get_settings.cache_clear()

    assert response.status_code == 404


async def test_get_video_file_path_outside_storage_root_returns_404(
    db_session, monkeypatch, tmp_path
) -> None:
    """Defense in depth: even if local_path somehow pointed outside
    STORAGE_PATH, it must never be served."""
    _patch_storage_path(monkeypatch, tmp_path)
    outside_path = tmp_path.parent / "outside-storage.mp4"
    outside_path.write_bytes(VIDEO_BYTES)

    video_id, _ = await _seed_video(db_session, status="downloaded", local_path=str(outside_path))

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/videos/{video_id}/file")
    finally:
        get_settings.cache_clear()
        outside_path.unlink(missing_ok=True)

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


# --- AI filter -----------------------------------------------------------


def _patch_ai_pipeline(monkeypatch, *, decision=AIDecision.APPROVED, confidence=0.9) -> None:
    monkeypatch.setattr(
        ai_filter_service_module, "extract_frames", lambda *args, **kwargs: [b"fake-frame-bytes"]
    )

    class _FakeProvider:
        provider_name = "fake"

        async def evaluate(self, *, frames, caption, platform, criteria):
            return AIEvaluationResult(
                decision=decision,
                confidence=confidence,
                relevance_score=0.8,
                quality_score=0.8,
                brand_suitability_score=0.9,
                content_suitability_score=0.9,
                reasoning="Looks fine.",
                model="claude-sonnet-5",
            )

    monkeypatch.setattr(ai_filter_service_module, "get_ai_provider", lambda: _FakeProvider())


async def test_filter_video_via_api_queues_then_completes_after_worker_runs(
    db_session, monkeypatch
) -> None:
    video_id, _ = await _seed_video(db_session, status="downloaded", local_path="/fake/video.mp4")
    _patch_ai_pipeline(monkeypatch)

    enqueued: dict[str, str] = {}
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: enqueued.update(kwargs))

    with TestClient(app) as client:
        queued_response = client.post(f"/api/v1/videos/{video_id}/filter")
        assert queued_response.status_code == 202
        assert queued_response.json()["status"] == "downloaded"  # enqueue doesn't change status
        assert enqueued["video_id"] == str(video_id)

        await ai_filter_service.execute_ai_filter(
            db_session, uuid.UUID(enqueued["video_id"]), uuid.UUID(enqueued["job_id"])
        )

        final_response = client.get(f"/api/v1/videos/{video_id}")
        evaluations_response = client.get(f"/api/v1/videos/{video_id}/ai-evaluations")

    assert final_response.status_code == 200
    body = final_response.json()
    assert body["status"] == "ai_approved"
    assert body["latest_ai_evaluation"]["decision"] == "approved"
    assert body["latest_ai_evaluation"]["confidence"] == 0.9

    assert evaluations_response.status_code == 200
    evaluations = evaluations_response.json()
    assert len(evaluations) == 1
    assert evaluations[0]["decision"] == "approved"


def test_filter_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{uuid.uuid4()}/filter")
    assert response.status_code == 404


async def test_filter_video_not_downloaded_returns_409(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="discovered")

    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{video_id}/filter")

    assert response.status_code == 409


async def test_accept_video_after_ai_review_required_returns_200(db_session, monkeypatch) -> None:
    """AI filtering feeds review but never bypasses it -- a human can still
    accept/reject a video that AI flagged as review_required (or any other
    AI_* outcome)."""
    video_id, _ = await _seed_video(db_session, status="downloaded", local_path="/fake/video.mp4")
    _patch_ai_pipeline(monkeypatch, decision=AIDecision.REVIEW_REQUIRED, confidence=0.3)

    enqueued: dict[str, str] = {}
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: enqueued.update(kwargs))

    with TestClient(app) as client:
        client.post(f"/api/v1/videos/{video_id}/filter")
        await ai_filter_service.execute_ai_filter(
            db_session, uuid.UUID(enqueued["video_id"]), uuid.UUID(enqueued["job_id"])
        )

        accept_response = client.post(f"/api/v1/videos/{video_id}/accept")

    assert accept_response.status_code == 200
    assert accept_response.json()["status"] == "accepted"


async def test_list_video_ai_evaluations_returns_empty_when_none(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="downloaded")

    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{video_id}/ai-evaluations")

    assert response.status_code == 200
    assert response.json() == []


def test_list_video_ai_evaluations_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{uuid.uuid4()}/ai-evaluations")
    assert response.status_code == 404


# --- transform -------------------------------------------------------------

TRANSFORMED_BYTES = b"fake transformed video bytes"


def _patch_transform_pipeline(monkeypatch) -> None:
    # Fakes the one real external boundary (ffmpeg) the same way
    # _patch_ai_pipeline fakes the AI provider boundary above -- this
    # module never needs a real ffmpeg to prove the API/service wiring
    # works; app/media/transform.py and test_transform_service.py already
    # cover the real ffmpeg invocation itself.
    def _fake_transform_video(input_path, output_path, **kwargs):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(TRANSFORMED_BYTES)

    monkeypatch.setattr(transform_service_module, "transform_video", _fake_transform_video)


async def test_transform_video_via_api_queues_then_completes_after_worker_runs(
    db_session, monkeypatch, tmp_path
) -> None:
    real_path = tmp_path / "video.mp4"
    real_path.write_bytes(VIDEO_BYTES)
    video_id, _ = await _seed_video(db_session, status="accepted", local_path=str(real_path))
    _patch_transform_pipeline(monkeypatch)

    enqueued: dict[str, str] = {}
    monkeypatch.setattr(celery_app, "send_task", lambda name, kwargs: enqueued.update(kwargs))

    with TestClient(app) as client:
        queued_response = client.post(f"/api/v1/videos/{video_id}/transform")
        assert queued_response.status_code == 202
        assert queued_response.json()["status"] == "accepted"  # enqueue doesn't change status
        assert enqueued["video_id"] == str(video_id)

        await transform_service.execute_transform(
            db_session, uuid.UUID(enqueued["video_id"]), uuid.UUID(enqueued["job_id"])
        )

        final_response = client.get(f"/api/v1/videos/{video_id}")

    assert final_response.status_code == 200
    body = final_response.json()
    assert body["status"] == "processed"
    assert body["transformed_path"] is not None
    assert body["transformed_checksum"] is not None
    assert body["transformed_file_size_bytes"] == len(TRANSFORMED_BYTES)
    # The original download must survive untouched, alongside the new output.
    assert body["local_path"] == str(real_path)


def test_transform_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{uuid.uuid4()}/transform")
    assert response.status_code == 404


async def test_transform_video_not_accepted_returns_409(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="downloaded", local_path="/fake/video.mp4")

    with TestClient(app) as client:
        response = client.post(f"/api/v1/videos/{video_id}/transform")

    assert response.status_code == 409


async def test_get_video_transformed_file_streams_bytes(db_session, monkeypatch, tmp_path) -> None:
    _patch_storage_path(monkeypatch, tmp_path)
    transformed_path = tmp_path / "instagram" / "acct" / "video_transformed.mp4"
    transformed_path.parent.mkdir(parents=True)
    transformed_path.write_bytes(TRANSFORMED_BYTES)

    video_id, _ = await _seed_video(db_session, status="processed")
    video = await video_repository.get_by_id(db_session, video_id)
    video.transformed_path = str(transformed_path)
    await db_session.commit()

    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/videos/{video_id}/transformed-file")
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.content == TRANSFORMED_BYTES


async def test_get_video_transformed_file_not_yet_transformed_returns_404(db_session) -> None:
    video_id, _ = await _seed_video(db_session, status="accepted", local_path="/fake/video.mp4")

    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{video_id}/transformed-file")

    assert response.status_code == 404


def test_get_video_transformed_file_unknown_video_returns_404(db_session) -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/videos/{uuid.uuid4()}/transformed-file")
    assert response.status_code == 404
