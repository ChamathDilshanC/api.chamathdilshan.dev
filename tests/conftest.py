"""Shared fixtures: a fresh database per test and helpers to sign in.

Tests use a throwaway SQLite file. Set TEST_DATABASE_URL to a local PostgreSQL
database (postgresql+asyncpg://...@localhost or 127.0.0.1) to run the same suite
on PostgreSQL; every table in it is dropped and recreated for each test, so
point it only at a database made for this. Remote hosts are refused.
"""

import asyncio
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import app.models  # noqa: F401 — registers tables
from app.api.auth import routes as auth_routes
from app.core import db as db_module
from app.core.config import settings
from app.integrations import cloudinary
from app.integrations.google import GoogleIdentity
from app.main import app
from app.security import rate_limit

ORIGIN = "http://localhost:3000"
OWNER = "chamathdilshan.dev@gmail.com"


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "test")
    monkeypatch.setattr(settings, "CACHE_ENABLED", False)
    monkeypatch.setattr(settings, "VERCEL_ENV", "")
    monkeypatch.setattr(settings, "CACHE_REVALIDATE_SECRET", "")
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setattr(settings, "NEXT_APP_URL", ORIGIN)
    monkeypatch.setattr(settings, "ADMIN_EMAIL", OWNER)
    monkeypatch.setattr(settings, "ADMIN_GOOGLE_SUB", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setattr(settings, "SESSION_SECRET", "test-session-secret-value")
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "demo")
    monkeypatch.setattr(settings, "CLOUDINARY_API_KEY", "1234")
    monkeypatch.setattr(settings, "CLOUDINARY_API_SECRET", "test-cloudinary-secret")
    monkeypatch.setattr(settings, "CLOUDINARY_SIGNATURE_ALGORITHM", "sha1")
    rate_limit.reset()


def _test_database(tmp_path: Path) -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        return f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}"
    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgresql") or parsed.hostname not in {
        "localhost",
        "127.0.0.1",
    }:
        raise pytest.UsageError("TEST_DATABASE_URL must be a local PostgreSQL database.")
    return url


@pytest.fixture(autouse=True)
def database(tmp_path: Path) -> Iterator[None]:
    url = _test_database(tmp_path)
    engine = create_async_engine(url, poolclass=NullPool)

    async def create() -> None:
        async with engine.begin() as conn:
            if not url.startswith("sqlite"):
                await conn.run_sync(db_module.Base.metadata.drop_all)
            await conn.run_sync(db_module.Base.metadata.create_all)

    asyncio.run(create())
    db_module.use_engine(engine)
    yield
    asyncio.run(engine.dispose())


class FakeCloudinary:
    """Stands in for the Admin API. Tests override `assets` to describe a file."""

    def __init__(self) -> None:
        self.assets: dict[str, dict[str, Any]] = {}
        self.destroyed: list[str] = []
        self.sources: dict[str, str] = {}

    def info(self, public_id: str, resource_type: str) -> dict[str, Any]:
        defaults = {
            "public_id": public_id,
            "format": "mp4" if resource_type == "video" else "jpg",
            "bytes": 120_000,
            "width": 2400,
            "height": 1600,
            "created_at": datetime.now(UTC).isoformat(),
        }
        value = {**defaults, **self.assets.get(public_id, {})}
        value.setdefault(
            "secure_url",
            f"https://res.cloudinary.com/demo/{resource_type}/upload/v1/{public_id}.{value['format']}",
        )
        return value


@pytest.fixture(autouse=True)
def cloudinary_fake(monkeypatch: pytest.MonkeyPatch) -> FakeCloudinary:
    """No test talks to the real Cloudinary account."""
    fake = FakeCloudinary()

    async def resource(public_id: str, resource_type: str) -> dict[str, Any]:
        return fake.info(public_id, resource_type)

    async def destroy(public_id: str, resource_type: str, **_: Any) -> None:
        fake.destroyed.append(public_id)

    async def fetch_text(url: str, limit: int) -> str:
        return fake.sources[url]

    async def unreachable(*_: Any, **__: Any) -> Any:
        raise cloudinary.CloudinaryError("tests do not reach Cloudinary")

    monkeypatch.setattr(cloudinary, "resource", resource)
    monkeypatch.setattr(cloudinary, "destroy", destroy)
    monkeypatch.setattr(cloudinary, "fetch_text", fetch_text)
    monkeypatch.setattr(cloudinary, "_admin_get", unreachable)
    monkeypatch.setattr(cloudinary, "rename", unreachable)
    return fake


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app, headers={"Origin": ORIGIN}) as c:
        yield c


@pytest.fixture
def sent_codes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Captures the one-time codes instead of emailing them."""
    codes: list[str] = []

    async def fake_send(to: str, code: str) -> None:
        codes.append(code)

    monkeypatch.setattr(auth_routes, "send_login_code", fake_send)
    return codes


@pytest.fixture
def google_identity(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Make the Google code exchange return the given identity."""

    def use(email: str = OWNER, verified: bool = True, sub: str = "1001") -> None:
        async def fake_exchange(code: str, verifier: str, nonce: str) -> GoogleIdentity:
            return GoogleIdentity(sub=sub, email=email, email_verified=verified,
                                  name="Chamath", picture="")

        monkeypatch.setattr(auth_routes, "exchange_code", fake_exchange)

    return use


def google_round_trip(client: TestClient) -> Any:
    """Start the Google flow and come back through the callback with the right state."""
    start = client.get("/api/auth/google/login", follow_redirects=False)
    assert start.status_code == 302
    state = start.headers["location"].split("state=", 1)[1].split("&", 1)[0]
    return client.get(
        f"/api/auth/google/callback?code=abc&state={state}", follow_redirects=False
    )


@pytest.fixture
def signed_in(
    client: TestClient, sent_codes: list[str], google_identity: Callable[..., None]
) -> TestClient:
    google_identity()
    res = google_round_trip(client)
    assert res.headers["location"].endswith("/ChamathDilshanC/verify")
    ok = client.post("/api/auth/verify", json={"code": sent_codes[-1]})
    assert ok.status_code == 200, ok.text
    return client
