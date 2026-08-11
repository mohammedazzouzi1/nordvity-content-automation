"""Tests for AnthropicAIProvider.

HTTP is mocked at the transport level (httpx.MockTransport, injected via
AsyncAnthropic's own `http_client` parameter) -- same convention as every
other provider test in this codebase (e.g. test_instagram_scraping_client.py).
Nothing here makes a real network call or requires a real API key.
"""
import anthropic
import httpx
import pytest

from app.models.enums import AIDecision, Platform
from app.providers.ai.anthropic_provider import AnthropicAIProvider
from app.providers.ai.base import (
    AIProviderAuthenticationError,
    AIProviderConfigurationError,
    AIProviderDataError,
    AIProviderUnavailableError,
)

FRAMES = [b"\xff\xd8fake-jpeg-bytes"]


def _tool_use_response(*, decision="approved", confidence=0.9) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_123",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5",
            "stop_reason": "tool_use",
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 10},
            "content": [
                {
                    "type": "tool_use",
                    "id": "tool_1",
                    "name": "submit_evaluation",
                    "input": {
                        "decision": decision,
                        "confidence": confidence,
                        "relevance_score": 0.8,
                        "quality_score": 0.7,
                        "brand_suitability_score": 0.9,
                        "content_suitability_score": 0.95,
                        "reasoning": "Looks like relevant, brand-safe content.",
                    },
                }
            ],
        },
    )


def _response_with_input(input_dict: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_123",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5",
            "stop_reason": "tool_use",
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 10},
            "content": [
                {"type": "tool_use", "id": "tool_1", "name": "submit_evaluation", "input": input_dict}
            ],
        },
    )


def _valid_input(**overrides) -> dict:
    base = {
        "decision": "approved",
        "confidence": 0.9,
        "relevance_score": 0.8,
        "quality_score": 0.7,
        "brand_suitability_score": 0.9,
        "content_suitability_score": 0.95,
        "reasoning": "Looks like relevant, brand-safe content.",
    }
    base.update(overrides)
    return base


def _provider(handler) -> AnthropicAIProvider:
    return AnthropicAIProvider(
        api_key="test-key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def test_missing_api_key_raises_configuration_error():
    with pytest.raises(AIProviderConfigurationError):
        AnthropicAIProvider(api_key=None)
    with pytest.raises(AIProviderConfigurationError):
        AnthropicAIProvider(api_key="")


def test_provider_applies_explicit_timeout_not_sdk_default():
    # The SDK's own default timeout is several minutes -- far longer than
    # an operator or worker slot should ever be left hanging on one video.
    default_provider = AnthropicAIProvider(api_key="test-key")
    custom_provider = AnthropicAIProvider(api_key="test-key", timeout=12.5)

    assert custom_provider._client.timeout == 12.5
    assert default_provider._client.timeout != 12.5
    assert default_provider._client.timeout == 60.0


async def test_evaluate_parses_successful_tool_use_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return _tool_use_response(decision="approved", confidence=0.9)

    result = await _provider(handler).evaluate(
        frames=FRAMES, caption="A great video", platform=Platform.INSTAGRAM, criteria="Be nice."
    )

    assert result.decision == AIDecision.APPROVED
    assert result.confidence == 0.9
    assert result.relevance_score == 0.8
    assert result.quality_score == 0.7
    assert result.brand_suitability_score == 0.9
    assert result.content_suitability_score == 0.95
    assert "brand-safe" in result.reasoning
    assert result.model == "claude-sonnet-5"


async def test_evaluate_sends_frames_and_caption_as_multimodal_content():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        captured["messages"] = body["messages"]
        captured["tool_choice"] = body["tool_choice"]
        return _tool_use_response()

    await _provider(handler).evaluate(
        frames=FRAMES, caption="Hello world", platform=Platform.TIKTOK, criteria="criteria"
    )

    content = captured["messages"][0]["content"]
    assert content[0]["type"] == "image"
    assert content[0]["source"]["media_type"] == "image/jpeg"
    assert content[-1]["type"] == "text"
    assert "Hello world" in content[-1]["text"]
    assert "tiktok" in content[-1]["text"]
    assert captured["tool_choice"] == {"type": "tool", "name": "submit_evaluation"}


async def test_evaluate_missing_tool_use_block_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "msg_123",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5",
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 10},
                "content": [{"type": "text", "text": "I refuse to call the tool."}],
            },
        )

    with pytest.raises(AIProviderDataError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


async def test_evaluate_malformed_tool_input_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "msg_123",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5",
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 10},
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tool_1",
                        "name": "submit_evaluation",
                        "input": {"decision": "approved"},  # missing required fields
                    }
                ],
            },
        )

    with pytest.raises(AIProviderDataError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


@pytest.mark.parametrize(
    "field", ["confidence", "relevance_score", "quality_score", "brand_suitability_score", "content_suitability_score"]
)
@pytest.mark.parametrize("bad_value", [-0.1, 1.5, 100])
async def test_evaluate_out_of_range_score_raises_data_error(field, bad_value):
    """The tool schema's 0-1 min/max is only a hint to the model -- nothing
    stops a malformed/hallucinated response from violating it, so this
    must be validated (and rejected, not silently clamped) before the
    result is ever persisted."""
    def handler(request: httpx.Request) -> httpx.Response:
        return _response_with_input(_valid_input(**{field: bad_value}))

    with pytest.raises(AIProviderDataError, match=field):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


async def test_evaluate_empty_reasoning_raises_data_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return _response_with_input(_valid_input(reasoning="   "))

    with pytest.raises(AIProviderDataError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


async def test_evaluate_authentication_error_maps_to_provider_authentication_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"type": "error", "error": {"type": "authentication_error", "message": "bad key"}},
        )

    with pytest.raises(AIProviderAuthenticationError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


async def test_evaluate_rate_limit_maps_to_provider_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}},
        )

    with pytest.raises(AIProviderUnavailableError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


async def test_evaluate_server_error_maps_to_provider_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={"type": "error", "error": {"type": "api_error", "message": "oops"}},
        )

    with pytest.raises(AIProviderUnavailableError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )


async def test_evaluate_connection_error_maps_to_provider_unavailable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(AIProviderUnavailableError):
        await _provider(handler).evaluate(
            frames=FRAMES, caption=None, platform=Platform.INSTAGRAM, criteria="criteria"
        )
