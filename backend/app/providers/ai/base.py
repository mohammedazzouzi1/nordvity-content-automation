"""Provider abstraction for AI content-filtering.

Mirrors `app/providers/social/base.py`'s shape deliberately: an `AIProvider`
is the only thing in this codebase allowed to know how a specific AI
vendor's API is shaped, and the same typed-error taxonomy pattern (mapped to
HTTP statuses by the service layer, not here) is reused so
ai_filter_service.py can share `download_service.py`/`ingestion_service.py`'s
established error-ladder conventions instead of inventing a new one.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from app.models.enums import AIDecision, Platform


class AIProviderError(Exception):
    """Base class for all AI provider-layer errors."""


class UnsupportedAIProviderError(AIProviderError):
    """Raised when no provider is registered for a requested provider name."""


class AIProviderConfigurationError(AIProviderError):
    """Raised when our own provider credentials/configuration are missing
    or invalid -- a deployment/setup problem on our side, distinct from the
    vendor rejecting a well-formed request."""


class AIProviderAuthenticationError(AIProviderError):
    """Raised when the vendor rejects our credentials (e.g. an invalid or
    revoked API key), as opposed to us never having configured one."""


class AIProviderUnavailableError(AIProviderError):
    """Raised when the vendor's API cannot currently be reached, is
    rate-limiting us, or returned a server error -- from the caller's
    perspective all three call for the same response (back off, retry
    later), same reasoning as ProviderUnavailableError."""


class AIProviderDataError(AIProviderError):
    """Raised when the vendor returns a response that cannot be trusted or
    parsed into a structured evaluation result."""


@dataclass(frozen=True)
class AIEvaluationResult:
    """One AI provider's structured judgment of a single video."""

    decision: AIDecision
    confidence: float
    relevance_score: float
    quality_score: float
    brand_suitability_score: float
    content_suitability_score: float
    reasoning: str
    model: str


class AIProvider(ABC):
    """Contract every AI content-filtering provider must implement."""

    provider_name: ClassVar[str]

    @abstractmethod
    async def evaluate(
        self,
        *,
        frames: list[bytes],
        caption: str | None,
        platform: Platform,
        criteria: str,
    ) -> AIEvaluationResult:
        """Evaluates a video for suitability.

        `frames` are JPEG-encoded still frames extracted from the video
        (see app/media/frame_extraction.py) -- evaluation is visual, not
        caption-only, since "quality"/"brand suitability" cannot be
        honestly judged from text alone. `criteria` is Nordvity's
        configured brand/content description
        (settings.ai_filter_brand_criteria), included in the prompt so
        operators can tune what "suitable" means without a code change.
        """
