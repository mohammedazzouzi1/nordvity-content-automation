"""Opt-in live Instagram Business Discovery integration test.

This validates the *retained, currently-unused-by-default* API client
(`InstagramClient`) kept isolated for a future milestone — it does not
exercise the current scraping-based discovery path, which is not the
subject of further live-test investment right now.

NEVER runs as part of the normal test suite — `backend/pytest.ini` sets
`addopts = -m "not integration"`, so a bare `pytest` run always excludes
this file regardless of what's in the environment. Run it explicitly with:

    pytest -m integration tests/test_instagram_live.py

Requires real credentials to be explicitly set as environment variables:
    INSTAGRAM_ACCESS_TOKEN
    INSTAGRAM_BUSINESS_ACCOUNT_ID
    INSTAGRAM_LIVE_TEST_USERNAME   (a public Business/Creator account to query)

Fails with a clear skip message (not a confusing error) when any are
absent. Strictly read-only: only ever issues GET requests against Business
Discovery — never writes/modifies data on Instagram or in our own
database — and never prints the access token or a raw response body.
"""
import os

import pytest

from app.providers.social.instagram_client import InstagramClient

pytestmark = pytest.mark.integration


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(
            f"{name} not set — this live Instagram test requires explicit "
            "credentials and is never run automatically."
        )
    return value


async def test_live_business_discovery_returns_account_data():
    access_token = _require_env("INSTAGRAM_ACCESS_TOKEN")
    business_account_id = _require_env("INSTAGRAM_BUSINESS_ACCOUNT_ID")
    target_username = _require_env("INSTAGRAM_LIVE_TEST_USERNAME")

    client = InstagramClient(
        access_token=access_token, business_account_id=business_account_id
    )

    account = await client.get_account(target_username)

    assert account.get("username") == target_username
