"""Application configuration, loaded from environment variables."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Nordvity Content Automation"
    environment: str = "development"
    debug: bool = True
    database_url: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/nordvity"
    redis_url: str = "redis://redis:6379/0"

    # Local filesystem root for downloaded video files (see
    # app/storage/local_storage.py). Docker Compose mounts the repo-root
    # storage/ directory to this same relative path in both the backend
    # and worker containers.
    storage_path: str = "./storage"

    # Instagram Business Discovery API credentials (see
    # app/providers/social/instagram_client.py). NOT used by the current
    # discovery flow, which scrapes public profile pages instead (see
    # app/providers/social/instagram_scraping_client.py) and needs no
    # credentials at all. Kept here so a future milestone can switch
    # InstagramProvider back to the API-based client without adding new
    # config. If/when that happens: both must be set, obtained out-of-band
    # via Meta's Facebook Login for Business setup for our own connected
    # Instagram professional account — this app does not perform that OAuth
    # flow itself.
    instagram_access_token: str | None = None
    instagram_business_account_id: str | None = None
    instagram_api_version: str = "v21.0"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
