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

    # AI content-filtering (see app/providers/ai/). "anthropic" is the only
    # implemented provider today (see app/providers/ai/registry.py); the
    # field exists so a future vendor can be added and selected via
    # configuration alone.
    ai_provider: str = "anthropic"
    anthropic_api_key: str | None = None
    ai_model: str = "claude-sonnet-5"
    # Below this self-reported confidence, ai_filter_service overrides
    # whatever decision the model returned to REVIEW_REQUIRED -- a
    # deterministic safety net so a low-confidence "approved"/"rejected"
    # never silently skips human review.
    ai_filter_confidence_threshold: float = 0.6
    # Free-text brand/content description included in the evaluation
    # prompt (see anthropic_provider.py's system prompt) -- the
    # "configurable criteria" knob: operators can tune what "suitable"
    # means for Nordvity without a code change.
    ai_filter_brand_criteria: str = (
        "Content should be authentic, positive, and family-friendly. Avoid "
        "graphic violence, hate speech, sexual content, and low-effort or "
        "spammy footage."
    )
    ai_filter_frame_count: int = 3
    # Overrides for locating the ffmpeg/ffprobe binaries (see
    # app/media/frame_extraction.py) when they're not on PATH.
    ffmpeg_binary_path: str | None = None
    ffprobe_binary_path: str | None = None
    # Network timeout for the Anthropic API call itself (see
    # app/providers/ai/anthropic_provider.py) -- the SDK's own default is
    # several minutes, far longer than an operator waiting on a dashboard
    # action should ever be left hanging.
    ai_provider_timeout_seconds: float = 60.0

    # A PENDING/RUNNING job whose `updated_at` hasn't moved in longer than
    # this is treated as abandoned (its worker most likely crashed/was
    # killed mid-run) rather than genuinely still in flight -- see
    # app/services/job_staleness.py. Applied at the next enqueue attempt
    # for that source/video, not via a background sweep: no new
    # periodic-task infrastructure needed, and it self-heals exactly when
    # an operator would otherwise be stuck unable to retry.
    stale_job_threshold_seconds: int = 900

    # Video transformation (see app/media/transform.py,
    # app/services/transform_service.py). Deterministic
    # format/codec/resolution normalization -- never upscales, only caps.
    transform_max_width: int = 1920
    transform_max_height: int = 1080
    # x264's Constant Rate Factor: lower = higher quality/larger file,
    # higher = lower quality/smaller file. 23 is x264's own documented
    # default/"visually lossless for most content" value.
    transform_crf: int = 23
    transform_timeout_seconds: float = 600.0

    # Symmetric key encrypting every stored SocialAccount OAuth access/
    # refresh token at rest (see app/core/crypto.py, app/models/
    # social_account.py). Required before any destination account can be
    # connected -- generate with:
    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    credentials_encryption_key: str | None = None

    # Destination-account OAuth app credentials (see
    # app/providers/destinations/). These identify *our application* to
    # each platform -- obtained by registering a real app in that
    # platform's developer console, out-of-band; this codebase does not
    # and cannot create one itself. Instagram and Facebook share one Meta
    # app (both are Meta Graph API surfaces registered under Facebook
    # Login for Business); TikTok is entirely separate.
    meta_app_id: str | None = None
    meta_app_secret: str | None = None
    # Must exactly match a Valid OAuth Redirect URI configured in the Meta
    # app's Facebook Login for Business product settings.
    meta_oauth_redirect_uri: str | None = None

    tiktok_client_key: str | None = None
    tiktok_client_secret: str | None = None
    # TikTok rejects localhost/127.0.0.1/*.local redirect URIs outright --
    # must be a real HTTPS URL registered in the TikTok Developer Portal,
    # even for local development (a tunnel like ngrok is the usual
    # workaround).
    tiktok_oauth_redirect_uri: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
