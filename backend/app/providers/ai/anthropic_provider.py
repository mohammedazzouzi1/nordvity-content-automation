"""AI content-filtering provider backed by the Anthropic Claude API.

The only concrete AIProvider implementation today. Uses Claude's
vision + tool-use capabilities: video frames (see
app/media/frame_extraction.py) and the caption are sent as a multimodal
message, with a single forced tool call (`submit_evaluation`) as the
mechanism for getting a reliable, structured result back -- the standard,
documented pattern for structured output from Claude, rather than parsing
free-form prose.
"""
from __future__ import annotations

import base64

import anthropic
import httpx

from app.models.enums import AIDecision, Platform
from app.providers.ai.base import (
    AIEvaluationResult,
    AIProvider,
    AIProviderAuthenticationError,
    AIProviderConfigurationError,
    AIProviderDataError,
    AIProviderUnavailableError,
)

DEFAULT_MODEL = "claude-sonnet-5"
MAX_TOKENS = 1024
DEFAULT_TIMEOUT_SECONDS = 60.0

_SCORE_FIELDS = (
    "confidence",
    "relevance_score",
    "quality_score",
    "brand_suitability_score",
    "content_suitability_score",
)

_TOOL_NAME = "submit_evaluation"

_EVALUATION_TOOL = {
    "name": _TOOL_NAME,
    "description": "Submit the structured content evaluation result for this video.",
    "input_schema": {
        "type": "object",
        "properties": {
            "decision": {
                "type": "string",
                "enum": ["approved", "rejected", "review_required"],
                "description": "Overall suitability decision for republishing this content.",
            },
            "confidence": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "Your confidence in the decision itself, 0.0-1.0.",
            },
            "relevance_score": {"type": "number", "minimum": 0, "maximum": 1},
            "quality_score": {"type": "number", "minimum": 0, "maximum": 1},
            "brand_suitability_score": {"type": "number", "minimum": 0, "maximum": 1},
            "content_suitability_score": {"type": "number", "minimum": 0, "maximum": 1},
            "reasoning": {
                "type": "string",
                "description": "A short, specific explanation for the scores and decision.",
            },
        },
        "required": [
            "decision",
            "confidence",
            "relevance_score",
            "quality_score",
            "brand_suitability_score",
            "content_suitability_score",
            "reasoning",
        ],
    },
}

_SYSTEM_PROMPT = """You are a content moderation assistant for Nordvity, a social media \
content automation platform. You are shown several still frames sampled through a \
candidate video (in chronological order) and its original caption, if any. Judge whether \
this content is suitable for Nordvity to republish.

Brand and content criteria:
{criteria}

Score each dimension from 0.0 to 1.0:
- relevance_score: how relevant the content is to Nordvity's focus, per the criteria above
- quality_score: visual/production quality visible in the frames
- brand_suitability_score: fit with Nordvity's brand, per the criteria above
- content_suitability_score: general appropriateness (no graphic violence, hate speech, \
sexual content, or other clearly unsafe material)

Then choose one decision:
- "approved": clearly suitable on every dimension
- "rejected": clearly unsuitable on at least one dimension
- "review_required": borderline, ambiguous, or you lack enough visual information to \
decide confidently

Always call the submit_evaluation tool with your result. Do not guess wildly -- if the \
frames are unclear or contradictory, prefer "review_required" with a lower confidence \
over a confident-sounding but unfounded decision."""


class AnthropicAIProvider(AIProvider):
    provider_name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str = DEFAULT_MODEL,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not api_key:
            raise AIProviderConfigurationError(
                "Anthropic AI provider is not configured: ANTHROPIC_API_KEY must be set."
            )
        self._model = model
        # Explicit timeout: the SDK's own default is several minutes, far
        # longer than an operator waiting on a dashboard action -- or a
        # worker slot -- should ever be left hanging on one video.
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, http_client=http_client, timeout=timeout
        )

    async def evaluate(
        self,
        *,
        frames: list[bytes],
        caption: str | None,
        platform: Platform,
        criteria: str,
    ) -> AIEvaluationResult:
        content: list[dict] = []
        for frame in frames:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": base64.b64encode(frame).decode("ascii"),
                    },
                }
            )
        caption_text = caption.strip() if caption and caption.strip() else "(no caption)"
        content.append(
            {
                "type": "text",
                "text": f"Platform: {platform.value}\nCaption: {caption_text}",
            }
        )

        try:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=_SYSTEM_PROMPT.format(criteria=criteria),
                tools=[_EVALUATION_TOOL],
                tool_choice={"type": "tool", "name": _TOOL_NAME},
                messages=[{"role": "user", "content": content}],
            )
        except anthropic.AuthenticationError as exc:
            raise AIProviderAuthenticationError(
                "Anthropic rejected our API key."
            ) from exc
        except anthropic.RateLimitError as exc:
            raise AIProviderUnavailableError("Anthropic API rate-limited this request.") from exc
        except (anthropic.APITimeoutError, anthropic.APIConnectionError) as exc:
            raise AIProviderUnavailableError(
                f"Could not reach the Anthropic API: {exc.__class__.__name__}."
            ) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise AIProviderUnavailableError(
                    f"Anthropic API returned a server error (HTTP {exc.status_code})."
                ) from exc
            raise AIProviderDataError(
                f"Anthropic API rejected the request (HTTP {exc.status_code})."
            ) from exc

        return self._parse_response(response)

    def _parse_response(self, response) -> AIEvaluationResult:
        tool_use = next(
            (block for block in response.content if getattr(block, "type", None) == "tool_use"),
            None,
        )
        if tool_use is None or tool_use.name != _TOOL_NAME:
            raise AIProviderDataError(
                "Anthropic response did not include the expected submit_evaluation tool call."
            )

        payload = tool_use.input
        try:
            decision = AIDecision(payload["decision"])
            scores = {name: float(payload[name]) for name in _SCORE_FIELDS}
        except (KeyError, ValueError, TypeError) as exc:
            raise AIProviderDataError(
                f"Anthropic returned a malformed evaluation payload: {exc}"
            ) from exc

        # The tool schema declares 0-1 as a hint to the model, but nothing
        # actually stops a malformed/hallucinated response from returning
        # values outside that range -- validated here, before persistence,
        # rather than trusted or silently clamped (clamping could mask a
        # genuinely untrustworthy response).
        for name, value in scores.items():
            if not (0.0 <= value <= 1.0):
                raise AIProviderDataError(
                    f"Anthropic returned an out-of-range {name}: {value} (expected 0.0-1.0)."
                )

        reasoning = payload.get("reasoning")
        if not isinstance(reasoning, str) or not reasoning.strip():
            raise AIProviderDataError("Anthropic returned an empty or missing reasoning field.")

        return AIEvaluationResult(
            decision=decision,
            confidence=scores["confidence"],
            relevance_score=scores["relevance_score"],
            quality_score=scores["quality_score"],
            brand_suitability_score=scores["brand_suitability_score"],
            content_suitability_score=scores["content_suitability_score"],
            reasoning=reasoning,
            model=response.model,
        )
