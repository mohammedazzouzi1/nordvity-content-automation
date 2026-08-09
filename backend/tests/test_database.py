"""Database foundation tests: connection, migrations, models, constraints."""
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.enums import (
    Platform,
    ProcessingJobStatus,
    ProcessingJobType,
    PublicationStatus,
    VideoStatus,
)
from app.models.partner import Partner
from app.models.processing_job import ProcessingJob
from app.models.publication import Publication
from app.models.source import Source
from app.models.video import Video

EXPECTED_TABLES = {"partners", "sources", "videos", "processing_jobs", "publications"}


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
