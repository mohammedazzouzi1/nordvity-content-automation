"""Publication: tracks the (future) publication state of a Video to a platform.

Only publication *state* is tracked here — no social media API integration
happens in this milestone.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import Platform, PublicationStatus, platform_enum, publication_status_enum

if TYPE_CHECKING:
    from app.models.video import Video


class Publication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "publications"

    video_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("videos.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    platform: Mapped[Platform] = mapped_column(platform_enum, nullable=False, index=True)
    external_post_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[PublicationStatus] = mapped_column(
        publication_status_enum,
        nullable=False,
        default=PublicationStatus.PENDING,
        server_default=PublicationStatus.PENDING.value,
        index=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    video: Mapped["Video"] = relationship(back_populates="publications")
