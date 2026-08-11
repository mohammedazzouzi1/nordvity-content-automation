"""Source: a social media account/page belonging to a Partner."""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import Platform, platform_enum

if TYPE_CHECKING:
    from app.models.ingestion_job import IngestionJob
    from app.models.partner import Partner
    from app.models.video import Video


class Source(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sources"

    partner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    platform: Mapped[Platform] = mapped_column(
        platform_enum, nullable=False, index=True
    )
    profile_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    partner: Mapped["Partner"] = relationship(back_populates="sources")
    videos: Mapped[list["Video"]] = relationship(
        back_populates="source", lazy="selectin"
    )
    ingestion_jobs: Mapped[list["IngestionJob"]] = relationship(
        back_populates="source", lazy="selectin"
    )
