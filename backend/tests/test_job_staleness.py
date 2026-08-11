"""Unit tests for app/services/job_staleness.py's is_stale()."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.models.enums import ProcessingJobStatus
from app.services.job_staleness import is_stale


@dataclass
class _FakeJob:
    status: ProcessingJobStatus
    updated_at: datetime


def _ago(seconds: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(seconds=seconds)


def test_pending_job_older_than_threshold_is_stale():
    job = _FakeJob(status=ProcessingJobStatus.PENDING, updated_at=_ago(1000))
    assert is_stale(job, threshold_seconds=900) is True


def test_running_job_older_than_threshold_is_stale():
    job = _FakeJob(status=ProcessingJobStatus.RUNNING, updated_at=_ago(1000))
    assert is_stale(job, threshold_seconds=900) is True


def test_job_within_threshold_is_not_stale():
    job = _FakeJob(status=ProcessingJobStatus.RUNNING, updated_at=_ago(10))
    assert is_stale(job, threshold_seconds=900) is False


def test_job_exactly_at_threshold_is_not_stale():
    job = _FakeJob(status=ProcessingJobStatus.RUNNING, updated_at=_ago(900))
    assert is_stale(job, threshold_seconds=900) is False


def test_completed_job_is_never_stale_regardless_of_age():
    job = _FakeJob(status=ProcessingJobStatus.COMPLETED, updated_at=_ago(999999))
    assert is_stale(job, threshold_seconds=900) is False


def test_failed_job_is_never_stale_regardless_of_age():
    job = _FakeJob(status=ProcessingJobStatus.FAILED, updated_at=_ago(999999))
    assert is_stale(job, threshold_seconds=900) is False
