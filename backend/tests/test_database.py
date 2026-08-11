"""Database foundation tests: connection, migrations, models, constraints."""
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.ai_evaluation import AIEvaluation
from app.models.enums import (
    AIDecision,
    Platform,
    ProcessingJobStatus,
    ProcessingJobType,
    PublicationStatus,
    SocialAccountStatus,
    VideoStatus,
)
from app.models.ingestion_job import IngestionJob
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.publication import Publication
from app.models.social_account import SocialAccount
from app.models.source import Source
from app.models.video import Video

EXPECTED_TABLES = {
    "partners", "sources", "videos", "processing_jobs", "publications", "ingestion_jobs",
    "ai_evaluations", "social_accounts",
}


async def test_database_connection_works(db_session):
    result = await db_session.execute(text("SELECT 1"))
    assert result.scalar_one() == 1


async def test_migrations_applied_expected_tables(db_session):
    result = await db_session.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        )
    )
    tables = {row[0] for row in result.all()}
    assert EXPECTED_TABLES.issubset(tables)


async def test_partner_create_and_retrieve(db_session):
    partner = Partner(name="Acme Media", description="A test partner")
    db_session.add(partner)
    await db_session.commit()
    await db_session.refresh(partner)

    fetched = await db_session.get(Partner, partner.id)
    assert fetched is not None
    assert fetched.name == "Acme Media"
    assert fetched.is_active is True
    assert fetched.created_at is not None
    assert fetched.updated_at is not None


async def test_source_linked_to_partner(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.INSTAGRAM,
        profile_url="https://instagram.com/acme",
    )
    db_session.add(source)
    await db_session.commit()

    result = await db_session.execute(select(Partner).where(Partner.id == partner.id))
    fetched_partner = result.scalar_one()
    assert len(fetched_partner.sources) == 1
    assert fetched_partner.sources[0].platform == Platform.INSTAGRAM


async def test_video_linked_to_source(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.TIKTOK,
        profile_url="https://tiktok.com/@acme",
    )
    db_session.add(source)
    await db_session.commit()

    video = Video(
        source_id=source.id,
        external_id="video-123",
        source_url="https://tiktok.com/@acme/video/123",
    )
    db_session.add(video)
    await db_session.commit()
    await db_session.refresh(video)

    assert video.status == VideoStatus.DISCOVERED
    result = await db_session.execute(select(Source).where(Source.id == source.id))
    fetched_source = result.scalar_one()
    assert len(fetched_source.videos) == 1


async def test_duplicate_source_external_id_rejected(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()

    source = Source(
        partner_id=partner.id,
        platform=Platform.TIKTOK,
        profile_url="https://tiktok.com/@acme",
    )
    db_session.add(source)
    await db_session.commit()

    db_session.add(
        Video(source_id=source.id, external_id="dupe", source_url="https://a")
    )
    await db_session.commit()

    db_session.add(
        Video(source_id=source.id, external_id="dupe", source_url="https://b")
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_processing_job_linked_to_video(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    source = Source(
        partner_id=partner.id, platform=Platform.FACEBOOK, profile_url="https://fb.com/acme"
    )
    db_session.add(source)
    await db_session.commit()
    video = Video(source_id=source.id, external_id="vid-1", source_url="https://a")
    db_session.add(video)
    await db_session.commit()

    job = ProcessingJob(
        video_id=video.id,
        job_type=ProcessingJobType.DOWNLOAD,
        status=ProcessingJobStatus.PENDING,
    )
    db_session.add(job)
    await db_session.commit()
    await db_session.refresh(job)

    result = await db_session.execute(select(Video).where(Video.id == video.id))
    fetched_video = result.scalar_one()
    assert len(fetched_video.processing_jobs) == 1
    assert fetched_video.processing_jobs[0].job_type == ProcessingJobType.DOWNLOAD


async def test_publication_linked_to_video(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    source = Source(
        partner_id=partner.id, platform=Platform.FACEBOOK, profile_url="https://fb.com/acme"
    )
    db_session.add(source)
    await db_session.commit()
    video = Video(source_id=source.id, external_id="vid-2", source_url="https://a")
    db_session.add(video)
    await db_session.commit()

    publication = Publication(
        video_id=video.id, platform=Platform.FACEBOOK, status=PublicationStatus.PENDING
    )
    db_session.add(publication)
    await db_session.commit()

    result = await db_session.execute(select(Video).where(Video.id == video.id))
    fetched_video = result.scalar_one()
    assert len(fetched_video.publications) == 1
    assert fetched_video.publications[0].platform == Platform.FACEBOOK


async def test_ingestion_job_linked_to_source(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    source = Source(
        partner_id=partner.id, platform=Platform.INSTAGRAM, profile_url="https://instagram.com/acme"
    )
    db_session.add(source)
    await db_session.commit()

    job = IngestionJob(source_id=source.id, status=ProcessingJobStatus.PENDING)
    db_session.add(job)
    await db_session.commit()
    await db_session.refresh(job)

    result = await db_session.execute(select(Source).where(Source.id == source.id))
    fetched_source = result.scalar_one()
    assert len(fetched_source.ingestion_jobs) == 1
    assert fetched_source.ingestion_jobs[0].status == ProcessingJobStatus.PENDING


async def test_ai_evaluation_linked_to_video_newest_first(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    source = Source(
        partner_id=partner.id, platform=Platform.INSTAGRAM, profile_url="https://instagram.com/acme"
    )
    db_session.add(source)
    await db_session.commit()
    video = Video(source_id=source.id, external_id="vid-3", source_url="https://a")
    db_session.add(video)
    await db_session.commit()

    older = AIEvaluation(
        video_id=video.id, decision=AIDecision.REVIEW_REQUIRED, provider="fake", model="m1"
    )
    db_session.add(older)
    await db_session.commit()

    newer = AIEvaluation(video_id=video.id, decision=AIDecision.APPROVED, provider="fake", model="m1")
    db_session.add(newer)
    await db_session.commit()

    result = await db_session.execute(select(Video).where(Video.id == video.id))
    fetched_video = result.scalar_one()
    assert len(fetched_video.ai_evaluations) == 2
    # Newest first (Video.ai_evaluations' relationship order_by).
    assert fetched_video.ai_evaluations[0].id == newer.id
    assert fetched_video.latest_ai_evaluation.id == newer.id


async def test_social_account_linked_to_partner(db_session):
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()

    account = SocialAccount(
        partner_id=partner.id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-account-1",
        username="acmehandle",
        access_token_encrypted="ciphertext-not-a-real-token",
    )
    db_session.add(account)
    await db_session.commit()
    await db_session.refresh(account)

    result = await db_session.execute(select(Partner).where(Partner.id == partner.id))
    fetched_partner = result.scalar_one()
    assert len(fetched_partner.social_accounts) == 1
    assert fetched_partner.social_accounts[0].external_account_id == "ig-account-1"
    assert fetched_partner.social_accounts[0].status == SocialAccountStatus.CONNECTED


async def test_duplicate_social_account_per_partner_platform_rejected(db_session):
    """Proves the (partner_id, platform, external_account_id) unique
    constraint: the same destination account can't be connected twice for
    one partner, but a *different* external_account_id on the same
    platform (a second, distinct Instagram destination account) is fine --
    this app makes no "one account per platform" assumption."""
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    partner_id = partner.id  # read before rollback below expires `partner`

    first = SocialAccount(
        partner_id=partner_id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-account-1",
        access_token_encrypted="ciphertext-1",
    )
    db_session.add(first)
    await db_session.commit()

    duplicate = SocialAccount(
        partner_id=partner_id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-account-1",
        access_token_encrypted="ciphertext-2",
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    second_account = SocialAccount(
        partner_id=partner_id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-account-2",
        access_token_encrypted="ciphertext-3",
    )
    db_session.add(second_account)
    await db_session.commit()  # does not raise -- distinct external_account_id


async def test_duplicate_active_ingestion_job_per_source_rejected(db_session):
    """Proves the partial unique index (source_id WHERE status IN
    pending/running) at the DB level -- the actual correctness guarantee
    behind enqueue_ingestion's best-effort app-level in-flight check."""
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    source = Source(
        partner_id=partner.id, platform=Platform.INSTAGRAM, profile_url="https://instagram.com/acme2"
    )
    db_session.add(source)
    await db_session.commit()

    db_session.add(IngestionJob(source_id=source.id, status=ProcessingJobStatus.PENDING))
    await db_session.commit()

    db_session.add(IngestionJob(source_id=source.id, status=ProcessingJobStatus.RUNNING))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_multiple_terminal_ingestion_jobs_per_source_allowed(db_session):
    """The unique index is partial (only PENDING/RUNNING) -- a source's
    ingestion history (repeated COMPLETED/FAILED runs) must not be
    constrained, or normal repeated ingestion would break."""
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    source = Source(
        partner_id=partner.id, platform=Platform.INSTAGRAM, profile_url="https://instagram.com/acme3"
    )
    db_session.add(source)
    await db_session.commit()

    db_session.add(IngestionJob(source_id=source.id, status=ProcessingJobStatus.COMPLETED))
    await db_session.commit()

    db_session.add(IngestionJob(source_id=source.id, status=ProcessingJobStatus.COMPLETED))
    await db_session.commit()  # must not raise

    result = await db_session.execute(select(Source).where(Source.id == source.id))
    fetched_source = result.scalar_one()
    assert len(fetched_source.ingestion_jobs) == 2


async def test_invalid_foreign_key_rejected(db_session):
    db_session.add(
        Source(
            partner_id=uuid.uuid4(),
            platform=Platform.INSTAGRAM,
            profile_url="https://instagram.com/ghost",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
