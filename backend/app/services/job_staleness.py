"""Shared logic for detecting a job "stuck" from a crashed/killed worker.

A worker that dies mid-run (OOM-killed, container restarted, hard-killed
process) leaves its job PENDING or RUNNING forever with no error message
-- and every enqueue_* function's "already in flight, don't enqueue a
duplicate" guard would otherwise treat that stuck job as genuinely active
forever, permanently blocking any future retry with no operator action
able to recover it. That is the specific failure mode this module exists
to prevent, not general progress monitoring.

A job's `updated_at` (TimestampMixin's `onupdate=func.now()`) is touched
by every mark_running/mark_completed/mark_failed call, so its age is a
reasonable proxy for "is a worker actually still working on this" -- not
perfect (a worker legitimately still mid-run past the threshold looks
identical to a crashed one, and reclaiming it means a job's `execute_*`
half could still write to a job/video that's since been re-enqueued by a
concurrent request; both call sites' own error handling already tolerates
a job/video in an unexpected state, so this is an accepted, deliberate
trade-off, not an oversight), but it turns "permanently stuck forever"
into "self-heals on the next retry attempt", which is what matters.
"""
from datetime import datetime, timedelta, timezone
from typing import Protocol

from app.models.enums import ProcessingJobStatus

_ACTIVE_STATUSES = (ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING)


class StaleableJob(Protocol):
    status: ProcessingJobStatus
    updated_at: datetime


def is_stale(job: StaleableJob, *, threshold_seconds: int) -> bool:
    if job.status not in _ACTIVE_STATUSES:
        return False
    age = datetime.now(timezone.utc) - job.updated_at
    return age > timedelta(seconds=threshold_seconds)
