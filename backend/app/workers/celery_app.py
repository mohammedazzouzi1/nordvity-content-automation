"""Celery application. `ping` only verifies worker/Redis connectivity;
real business tasks live in their own modules, listed in `include` so the
real worker process (`celery -A app.workers.celery_app worker`) registers
them, not just test imports.
"""
from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "nordvity",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "app.workers.ingestion_tasks",
        "app.workers.download_tasks",
        "app.workers.ai_filter_tasks",
        "app.workers.transform_tasks",
    ],
)


@celery_app.task(name="app.workers.ping")
def ping() -> str:
    return "pong"
