"""Security checks for the Instagram integration.

Covers the retained (currently unused-by-default) Business Discovery API
client: its access token must never leak into exception
messages/representations, and test fixtures must never contain anything
that looks like a real credential. The current scraping-based discovery
path uses no credentials at all; its guard against sending
authentication/session data is covered in test_instagram_scraping_client.py.

(".env is never committed" and "no secrets staged" are verified as part
of the actual git commit process, not here — that's a repository-hygiene
check, not application behavior.)
"""
import re
from pathlib import Path

import httpx
import pytest

from app.providers.social.base import ProviderAuthenticationError, ProviderUnavailableError
from app.providers.social.instagram_client import InstagramClient

_DISTINCTIVE_FAKE_TOKEN = "SECRET-TOKEN-SHOULD-NEVER-LEAK-abc123xyz"


def _client_with_token(handler, token: str) -> InstagramClient:
    return InstagramClient(
        access_token=token,
        business_account_id="biz-123",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


async def test_token_not_leaked_on_network_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await _client_with_token(handler, _DISTINCTIVE_FAKE_TOKEN).get_media("acmehandle")

    assert _DISTINCTIVE_FAKE_TOKEN not in str(exc_info.value)
    assert _DISTINCTIVE_FAKE_TOKEN not in repr(exc_info.value)


async def test_token_not_leaked_on_graph_auth_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "Invalid OAuth token", "code": 190}})

    with pytest.raises(ProviderAuthenticationError) as exc_info:
        await _client_with_token(handler, _DISTINCTIVE_FAKE_TOKEN).get_media("acmehandle")

    assert _DISTINCTIVE_FAKE_TOKEN not in str(exc_info.value)


async def test_token_not_leaked_on_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out", request=request)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await _client_with_token(handler, _DISTINCTIVE_FAKE_TOKEN).get_media("acmehandle")

    assert _DISTINCTIVE_FAKE_TOKEN not in str(exc_info.value)


def test_no_real_looking_access_tokens_in_test_source_files():
    """Guards against ever accidentally pasting a real Meta access token
    into a fixture. Real long-lived Meta user/page tokens are long
    (100+ chars) and commonly start with 'EAA'; our fixtures intentionally
    use short, obviously-fake placeholder strings instead."""
    real_token_pattern = re.compile(r"\bEAA[A-Za-z0-9]{80,}\b")

    tests_dir = Path(__file__).parent
    offending_files = []
    for path in tests_dir.glob("*.py"):
        content = path.read_text(encoding="utf-8")
        if real_token_pattern.search(content):
            offending_files.append(path.name)

    assert offending_files == []


def test_env_example_has_no_real_instagram_credentials():
    # .env.example lives at the repo root, one level above `backend/`. That
    # layout is only reachable on the host — inside the Docker backend
    # container, only `backend/` itself is mounted (see docker-compose.yml),
    # so the file legitimately doesn't exist there. Skip rather than assume
    # a fixed path depth that only holds on the host.
    env_example = Path(__file__).parents[2] / ".env.example"
    if not env_example.exists():
        pytest.skip(".env.example is not reachable from this environment (expected in Docker)")
    content = env_example.read_text(encoding="utf-8")

    for line in content.splitlines():
        if line.startswith("INSTAGRAM_ACCESS_TOKEN=") or line.startswith(
            "INSTAGRAM_BUSINESS_ACCOUNT_ID="
        ):
            value = line.split("=", 1)[1].strip()
            assert value == "", f"{line!r} must document only the variable name, not a value"
