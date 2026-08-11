"""Tests for app/repositories/social_account_repository.py -- in particular,
that tokens are genuinely encrypted at rest (the raw DB column never holds
plaintext) and correctly round-trip through decrypt.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from app.models.enums import Platform, SocialAccountStatus
from app.models.partner import Partner
from app.repositories import social_account_repository


async def _make_partner(db_session) -> uuid.UUID:
    partner = Partner(name="Acme Media")
    db_session.add(partner)
    await db_session.commit()
    return partner.id


async def test_create_encrypts_tokens_at_rest(db_session):
    partner_id = await _make_partner(db_session)

    account = await social_account_repository.create(
        db_session,
        partner_id=partner_id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-1",
        access_token="raw-access-token-value",
        refresh_token="raw-refresh-token-value",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        scopes="pages_manage_posts,instagram_content_publish",
        username="acmehandle",
    )

    assert "raw-access-token-value" not in account.access_token_encrypted
    assert "raw-refresh-token-value" not in account.refresh_token_encrypted
    assert account.status == SocialAccountStatus.CONNECTED


async def test_get_decrypted_tokens_roundtrip(db_session):
    partner_id = await _make_partner(db_session)
    account = await social_account_repository.create(
        db_session,
        partner_id=partner_id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-1",
        access_token="raw-access-token-value",
        refresh_token="raw-refresh-token-value",
        token_expires_at=None,
        scopes=None,
    )

    assert social_account_repository.get_decrypted_access_token(account) == "raw-access-token-value"
    assert social_account_repository.get_decrypted_refresh_token(account) == "raw-refresh-token-value"


async def test_create_without_refresh_token_leaves_it_null(db_session):
    partner_id = await _make_partner(db_session)
    account = await social_account_repository.create(
        db_session,
        partner_id=partner_id,
        platform=Platform.TIKTOK,
        external_account_id="tt-1",
        access_token="raw-access-token-value",
        refresh_token=None,
        token_expires_at=None,
        scopes=None,
    )

    assert account.refresh_token_encrypted is None
    assert social_account_repository.get_decrypted_refresh_token(account) is None


async def test_duplicate_platform_external_id_for_same_partner_raises_integrity_error(db_session):
    partner_id = await _make_partner(db_session)
    await social_account_repository.create(
        db_session,
        partner_id=partner_id,
        platform=Platform.INSTAGRAM,
        external_account_id="ig-1",
        access_token="token-1",
        refresh_token=None,
        token_expires_at=None,
        scopes=None,
    )

    try:
        await social_account_repository.create(
            db_session,
            partner_id=partner_id,
            platform=Platform.INSTAGRAM,
            external_account_id="ig-1",
            access_token="token-2",
            refresh_token=None,
            token_expires_at=None,
            scopes=None,
        )
        assert False, "expected IntegrityError"
    except IntegrityError:
        pass


async def test_list_by_partner_supports_multiple_accounts_same_platform(db_session):
    partner_id = await _make_partner(db_session)
    await social_account_repository.create(
        db_session, partner_id=partner_id, platform=Platform.INSTAGRAM,
        external_account_id="ig-1", access_token="t1", refresh_token=None,
        token_expires_at=None, scopes=None,
    )
    await social_account_repository.create(
        db_session, partner_id=partner_id, platform=Platform.INSTAGRAM,
        external_account_id="ig-2", access_token="t2", refresh_token=None,
        token_expires_at=None, scopes=None,
    )

    accounts = await social_account_repository.list_by_partner(db_session, partner_id)
    assert {a.external_account_id for a in accounts} == {"ig-1", "ig-2"}


async def test_update_tokens_reencrypts_and_clears_error_status(db_session):
    partner_id = await _make_partner(db_session)
    account = await social_account_repository.create(
        db_session, partner_id=partner_id, platform=Platform.FACEBOOK,
        external_account_id="fb-1", access_token="old-token", refresh_token=None,
        token_expires_at=None, scopes=None,
    )
    await social_account_repository.mark_status(
        db_session, account, status=SocialAccountStatus.EXPIRED, error_message="token expired"
    )

    updated = await social_account_repository.update_tokens(
        db_session,
        account,
        access_token="new-token",
        refresh_token="new-refresh",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )

    assert updated.status == SocialAccountStatus.CONNECTED
    assert updated.error_message is None
    assert social_account_repository.get_decrypted_access_token(updated) == "new-token"
    assert social_account_repository.get_decrypted_refresh_token(updated) == "new-refresh"


async def test_mark_status_records_error(db_session):
    partner_id = await _make_partner(db_session)
    account = await social_account_repository.create(
        db_session, partner_id=partner_id, platform=Platform.TIKTOK,
        external_account_id="tt-1", access_token="token", refresh_token=None,
        token_expires_at=None, scopes=None,
    )

    updated = await social_account_repository.mark_status(
        db_session, account, status=SocialAccountStatus.ERROR, error_message="platform rejected the token"
    )

    assert updated.status == SocialAccountStatus.ERROR
    assert updated.error_message == "platform rejected the token"


async def test_get_by_platform_and_external_id(db_session):
    partner_id = await _make_partner(db_session)
    created = await social_account_repository.create(
        db_session, partner_id=partner_id, platform=Platform.INSTAGRAM,
        external_account_id="ig-1", access_token="token", refresh_token=None,
        token_expires_at=None, scopes=None,
    )

    found = await social_account_repository.get_by_platform_and_external_id(
        db_session, partner_id, Platform.INSTAGRAM, "ig-1"
    )
    assert found is not None
    assert found.id == created.id

    missing = await social_account_repository.get_by_platform_and_external_id(
        db_session, partner_id, Platform.INSTAGRAM, "does-not-exist"
    )
    assert missing is None
