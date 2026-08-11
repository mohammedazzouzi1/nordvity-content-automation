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
    AI_APPROVED = "ai_approved"
    AI_REJECTED = "ai_rejected"
    AI_REVIEW_REQUIRED = "ai_review_required"
    AI_FAILED = "ai_failed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class ProcessingJobType(str, enum.Enum):
    DOWNLOAD = "download"
    FILTER = "filter"
    TRANSFORM = "transform"


class AIDecision(str, enum.Enum):
    """The outcome of one AI evaluation run for a Video.

    Distinct from VideoStatus's mirrored AI_* members: this is the
    evaluation's own recorded result (AIEvaluation.decision), while
    VideoStatus is the video's current pipeline position. AI_FAILED
    covers both "the model itself declined/errored on this content" and
    is also what the video status becomes if the FILTER job's own
    execution fails unexpectedly (see ai_filter_service.py).
    """

    APPROVED = "approved"
    REJECTED = "rejected"
    REVIEW_REQUIRED = "review_required"
    FAILED = "failed"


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


class SocialAccountStatus(str, enum.Enum):
    """Connection health of a destination SocialAccount, distinct from
    Video/Publication pipeline statuses -- this tracks whether the stored
    OAuth credential itself is usable right now."""

    CONNECTED = "connected"
    # The provider's own access token expired and no valid refresh_token
    # was available (or refresh itself failed) -- needs the operator to
    # reconnect via the OAuth flow again.
    EXPIRED = "expired"
    # The platform rejected the credential outright (revoked, permissions
    # changed, account suspended, etc.) -- distinct from EXPIRED, which is
    # the expected/recoverable-by-refresh case.
    ERROR = "error"
    # Operator-initiated disconnect. Row is kept (not deleted) as a
    # historical record of what was once connected.
    DISCONNECTED = "disconnected"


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
ai_decision_enum = SqlEnum(
    AIDecision,
    name="ai_decision",
    native_enum=True,
    values_callable=_values,
)
social_account_status_enum = SqlEnum(
    SocialAccountStatus,
    name="social_account_status",
    native_enum=True,
    values_callable=_values,
)
