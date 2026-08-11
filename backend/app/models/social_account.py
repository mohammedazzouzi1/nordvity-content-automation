"""SocialAccount: a destination account this Partner can publish videos to.

Distinct from Source (which points at an *external* account we only read
from, no credentials needed): a SocialAccount is an account *we* have
been authorized, via that platform's OAuth flow, to publish to on the
Partner's behalf. Multiple SocialAccounts per Partner per platform are
supported (e.g. three separate Instagram destination accounts) -- there
is no "one account per platform" assumption anywhere in this model.

access_token/refresh_token are never stored in plaintext -- see
app/core/crypto.py and app/repositories/social_account_repository.py,
the only code allowed to encrypt/decrypt them. This model's columns hold
ciphertext only; nothing here should ever be serialized directly into an
API response (see app/schemas/social_account.py's deliberately narrower
SocialAccountRead).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    Platform,
    SocialAccountStatus,
    platform_enum,
    social_account_status_enum,
)

if TYPE_CHECKING:
    from app.models.partner import Partner


class SocialAccount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "social_accounts"
    __table_args__ = (
        # A given platform account can only be connected once per Partner
        # -- reconnecting re-authorizes the same row (see
        # social_account_repository.upsert_connection) rather than
        # creating a duplicate. Different Partners *could* independently
        # connect the same external account; that's not this app's
        # problem to prevent.
        UniqueConstraint(
            "partner_id", "platform", "external_account_id",
            name="uq_social_accounts_partner_platform_external_id",
        ),
    )

    partner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    platform: Mapped[Platform] = mapped_column(platform_enum, nullable=False, index=True)
    # The platform's own stable identifier for this account (e.g. an
    # Instagram/Facebook Page ID, a TikTok open_id) -- never the
    # human-editable username, which the underlying account can rename.
    external_account_id: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    access_token_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Comma-separated granted OAuth scopes, as returned by the platform at
    # authorization time -- free text rather than a typed set, since each
    # platform's scope vocabulary is its own and this is informational
    # (surfaced in the dashboard), not something the app branches logic on.
    scopes: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[SocialAccountStatus] = mapped_column(
        social_account_status_enum,
        nullable=False,
        default=SocialAccountStatus.CONNECTED,
        server_default=SocialAccountStatus.CONNECTED.value,
        index=True,
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    partner: Mapped["Partner"] = relationship(back_populates="social_accounts")
