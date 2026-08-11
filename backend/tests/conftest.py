"""Shared pytest fixtures for database tests.

Tests run against a real PostgreSQL database (never SQLite) so that
constraints, enums, and Postgres-specific behavior are actually exercised.

The test database is always the app's configured database with a "_test"
suffix (e.g. "nordvity" -> "nordvity_test"), derived from DATABASE_URL so
this works unmodified both on the host (DATABASE_URL pointing at
"localhost") and inside the "backend" Docker container (DATABASE_URL
pointing at the "postgres" service). It is created on demand and migrated
with the project's real Alembic migrations before any test runs.
"""
import asyncio
import os
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _as_test_database_url(base_url: str) -> str:
    if base_url.startswith("postgresql://"):
        base_url = base_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    parts = urlsplit(base_url)
    db_name = parts.path.lstrip("/") or "nordvity"
    if not db_name.endswith("_test"):
        db_name = f"{db_name}_test"
    return urlunsplit((parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment))


TEST_DATABASE_URL = _as_test_database_url(
    os.environ.get(
        "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/nordvity"
    )
)
# Must be set before any `app.*` module is imported, so app.core.config.get_settings()
# (cached on first call) picks up the test database rather than the dev one.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# Fixed test-only Fernet key so social_account_repository's encrypt/decrypt
# calls work by default across the suite -- individual tests that need to
# exercise the "no key configured" failure path monkeypatch this back to
# None (see test_crypto.py) rather than every other test needing to set it
# itself.
os.environ.setdefault("CREDENTIALS_ENCRYPTION_KEY", "1oxQj9leUyudYbx38BC50CQA2K3wr23hnSSC3ObpGjw=")


async def _ensure_test_database_exists() -> None:
    parts = urlsplit(TEST_DATABASE_URL)
    db_name = parts.path.lstrip("/")
    admin_dsn = urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, parts.fragment))
    admin_dsn = admin_dsn.replace("postgresql+asyncpg://", "postgresql://")

    conn = await asyncpg.connect(admin_dsn)
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", db_name
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def apply_migrations():
    """Creates (if needed) and migrates the test database once per test run."""
    asyncio.run(_ensure_test_database_exists())

    alembic_cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    alembic_cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    command.upgrade(alembic_cfg, "head")
    yield
    command.downgrade(alembic_cfg, "base")


@pytest_asyncio.fixture(autouse=True)
async def _dispose_app_engine():
    """Disposes the app's module-level engine pool after every test.

    Each `with TestClient(app) as client:` block runs on its own anyio
    portal (its own event loop/thread). asyncpg connections are bound to
    the loop that created them, so a pooled connection left over from one
    TestClient block will crash if reused by the next one. Disposing here
    forces a fresh connection, bound to the current loop, on next use.
    """
    yield
    from app.db.session import engine as app_engine

    await app_engine.dispose()


@pytest_asyncio.fixture
async def db_session():
    """Yields an AsyncSession against the test database, then truncates all tables."""
    engine = create_async_engine(TEST_DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            yield session
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE partners, sources, videos, processing_jobs, "
                    "publications, ingestion_jobs, ai_evaluations, social_accounts "
                    "RESTART IDENTITY CASCADE"
                )
            )
        await engine.dispose()
