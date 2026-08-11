"""Partner: a service provider whose social content we monitor."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.social_account import SocialAccount
    from app.models.source import Source


class Partner(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "partners"

    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    sources: Mapped[list["Source"]] = relationship(
        back_populates="partner", lazy="selectin"
    )
    # Destination accounts this Partner can publish to -- see
    # app/models/social_account.py. Named distinctly from `sources`
    # (accounts we only read from) even though both are "this Partner's
    # platform accounts", because the two have entirely different
    # capabilities (credentialed write access vs. anonymous read).
    social_accounts: Mapped[list["SocialAccount"]] = relationship(
        back_populates="partner", lazy="selectin"
    )
