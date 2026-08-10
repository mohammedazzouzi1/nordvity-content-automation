"""Centralized enums / controlled value sets used across the database models.

Each Python enum is paired with a reusable SQLAlchemy `Enum` column type
(mapped to a native PostgreSQL enum type) so the same underlying DB type is
shared wherever a given enum is used across multiple tables (e.g. `Platform`
is used by both `Source` and `Publication`).
"""
import enum

from sqlalchemy import Enum as SqlEnum


class Platform(str, enum.Enum):
    """Social platform a Source belongs to, or a Publication targets."""

    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"
    FACEBOOK = "facebook"


class VideoStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class ProcessingJobType(str, enum.Enum):
    DOWNLOAD = "download"
    FILTER = "filter"
    TRANSFORM = "transform"


class ProcessingJobStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class PublicationStatus(str, enum.Enum):
    PENDING = "pending"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"


def _values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


platform_enum = SqlEnum(
    Platform, name="platform", native_enum=True, values_callable=_values
)
video_status_enum = SqlEnum(
    VideoStatus, name="video_status", native_enum=True, values_callable=_values
)
processing_job_type_enum = SqlEnum(
    ProcessingJobType,
    name="processing_job_type",
    native_enum=True,
    values_callable=_values,
)
processing_job_status_enum = SqlEnum(
    ProcessingJobStatus,
    name="processing_job_status",
    native_enum=True,
    values_callable=_values,
)
publication_status_enum = SqlEnum(
    PublicationStatus,
    name="publication_status",
    native_enum=True,
    values_callable=_values,
)
