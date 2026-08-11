"""Maps the configured AI provider name to its implementation.

Mirrors app/providers/social/registry.py's role: the single place that
needs to change when another AI vendor is added. Unlike the social
registry (one fixed provider per Platform), there's currently exactly one
AI provider; `settings.ai_provider` exists so a future vendor can be added
and selected via configuration without a code change at every call site.
"""
from app.core.config import get_settings
from app.providers.ai.anthropic_provider import AnthropicAIProvider
from app.providers.ai.base import AIProvider, UnsupportedAIProviderError


def get_ai_provider() -> AIProvider:
    settings = get_settings()
    if settings.ai_provider == "anthropic":
        return AnthropicAIProvider(
            api_key=settings.anthropic_api_key,
            model=settings.ai_model,
            timeout=settings.ai_provider_timeout_seconds,
        )
    raise UnsupportedAIProviderError(
        f"No AI provider registered for AI_PROVIDER='{settings.ai_provider}'."
    )
