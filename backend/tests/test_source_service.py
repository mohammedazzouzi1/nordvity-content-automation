"""Service-layer tests for source management: CRUD, activation, validation."""
import uuid

import pytest
from fastapi import HTTPException

from app.models.partner import Partner
from app.models.enums import Platform
from app.schemas.source import SourceCreate, SourceUpdate
from app.services import source_service


async def _make_partner(db_session) -> Partner:
    partner = Partner(name="Source Service Test Partner")
    db_session.add(partner)
    await db_session.commit()
    await db_session.refresh(partner)
    return partner


async def test_create_source_for_partner(db_session):
    partner = await _make_partner(db_session)
    source = await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.INSTAGRAM, profile_url="https://instagram.com/acme"),
    )

    assert source.partner_id == partner.id
    assert source.platform == Platform.INSTAGRAM
    assert source.profile_url == "https://www.instagram.com/acme/"
    assert source.external_id == "acme"
    assert source.is_active is True


async def test_create_source_for_unknown_partner_raises_404(db_session):
    with pytest.raises(HTTPException) as exc_info:
        await source_service.create_source_for_partner(
            db_session,
            uuid.uuid4(),
            SourceCreate(platform=Platform.INSTAGRAM, profile_url="https://instagram.com/acme"),
        )
    assert exc_info.value.status_code == 404


async def test_create_source_invalid_url_raises_422(db_session):
    partner = await _make_partner(db_session)
    with pytest.raises(HTTPException) as exc_info:
        await source_service.create_source_for_partner(
            db_session,
            partner.id,
            SourceCreate(platform=Platform.INSTAGRAM, profile_url="not-a-url"),
        )
    assert exc_info.value.status_code == 422


async def test_get_source_or_404(db_session):
    partner = await _make_partner(db_session)
    source = await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.TIKTOK, profile_url="https://www.tiktok.com/@acme"),
    )

    fetched = await source_service.get_source_or_404(db_session, source.id)
    assert fetched.id == source.id

    with pytest.raises(HTTPException) as exc_info:
        await source_service.get_source_or_404(db_session, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_list_sources_for_partner(db_session):
    partner = await _make_partner(db_session)
    await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.INSTAGRAM, profile_url="https://instagram.com/a"),
    )
    await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.TIKTOK, profile_url="https://www.tiktok.com/@b"),
    )

    sources = await source_service.list_sources_for_partner(db_session, partner.id)
    assert len(sources) == 2
    assert {s.platform for s in sources} == {Platform.INSTAGRAM, Platform.TIKTOK}


async def test_update_source_profile_url(db_session):
    partner = await _make_partner(db_session)
    source = await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.INSTAGRAM, profile_url="https://instagram.com/old"),
    )

    updated = await source_service.update_source(
        db_session, source.id, SourceUpdate(profile_url="https://instagram.com/new")
    )
    assert updated.profile_url == "https://www.instagram.com/new/"
    assert updated.external_id == "new"


async def test_update_source_invalid_url_raises_422(db_session):
    partner = await _make_partner(db_session)
    source = await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.INSTAGRAM, profile_url="https://instagram.com/old"),
    )

    with pytest.raises(HTTPException) as exc_info:
        await source_service.update_source(
            db_session, source.id, SourceUpdate(profile_url="not-a-url")
        )
    assert exc_info.value.status_code == 422


async def test_deactivate_and_reactivate_source(db_session):
    partner = await _make_partner(db_session)
    source = await source_service.create_source_for_partner(
        db_session,
        partner.id,
        SourceCreate(platform=Platform.FACEBOOK, profile_url="https://facebook.com/acme"),
    )
    assert source.is_active is True

    deactivated = await source_service.update_source(
        db_session, source.id, SourceUpdate(is_active=False)
    )
    assert deactivated.is_active is False

    reactivated = await source_service.update_source(
        db_session, source.id, SourceUpdate(is_active=True)
    )
    assert reactivated.is_active is True
