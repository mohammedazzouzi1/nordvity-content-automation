"""FastAPI application entry point."""
from fastapi import FastAPI

from app.api.health import router as health_router
from app.api.partners import router as partners_router
from app.api.sources import router as sources_router
from app.api.videos import router as videos_router
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name)

app.include_router(health_router)
app.include_router(partners_router)
app.include_router(sources_router)
app.include_router(videos_router)
