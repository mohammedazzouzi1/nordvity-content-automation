"""Minimal Celery application, used to verify worker/Redis connectivity.

No business jobs are defined here yet — that is scoped to a future milestone.
"""
from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "nordvity",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.ingestion_tasks"],
)


@celery_app.task(name="app.workers.ping")
def ping() -> str:
    return "pong"
