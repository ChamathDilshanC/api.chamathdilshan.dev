"""
@file system.py
@description Health of the services the site depends on. A check says "ok" only
when it was exercised just now; a present-but-unused key is "unverified". Details
never include credentials, addresses or raw error text.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-06
"""

import logging
import time

import httpx
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import cache
from app.core.config import settings
from app.core.db import utcnow
from app.integrations import cloudinary
from app.schemas.operations import CheckOut, SystemOut

log = logging.getLogger(__name__)


def _configured(check_id: str, label: str, present: object) -> CheckOut:
    if present:
        return CheckOut(
            id=check_id,
            label=label,
            status="unverified",
            detail="Configured. Not exercised by this check.",
        )
    return CheckOut(id=check_id, label=label, status="not_configured")


async def _database(db: AsyncSession) -> CheckOut:
    try:
        await db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        log.exception("database check failed")
        return CheckOut(id="database", label="Database", status="error", detail="Query failed.")
    return CheckOut(id="database", label="Database", status="ok", detail="Query answered.")


async def _cache() -> CheckOut:
    # Reports TLS, the key scope and the round trip; never the URL, which
    # carries the password.
    if settings.CACHE_ENABLED and settings.is_deployed and not cache.redis_url_is_tls():
        return CheckOut(
            id="cache", label="Cache", status="error", detail="REDIS_URL is not TLS; cache off."
        )
    redis = cache.get_redis()
    if redis is None:
        return CheckOut(id="cache", label="Cache", status="not_configured", detail="Disabled.")
    transport = "TLS" if cache.redis_url_is_tls() else "no TLS"
    try:
        started = time.perf_counter()
        await redis.ping()
        ms = (time.perf_counter() - started) * 1000
    except (RedisError, OSError):
        return CheckOut(id="cache", label="Cache", status="error", detail="Redis did not answer.")
    return CheckOut(
        id="cache",
        label="Cache",
        status="ok",
        detail=f"Redis answered in {ms:.0f} ms over {transport}; scope {settings.cache_scope}.",
    )


async def _cloudinary() -> CheckOut:
    if not settings.cloudinary_configured:
        return CheckOut(id="cloudinary", label="Cloudinary", status="not_configured")
    try:
        await cloudinary.ping()
    except cloudinary.CloudinaryError:
        return CheckOut(
            id="cloudinary", label="Cloudinary", status="error", detail="Ping was not accepted."
        )
    return CheckOut(id="cloudinary", label="Cloudinary", status="ok", detail="Ping accepted.")


async def _github() -> CheckOut:
    headers = {"Accept": "application/vnd.github+json"}
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            res = await client.get(f"{settings.GITHUB_API_URL}/rate_limit", headers=headers)
        res.raise_for_status()
        remaining = int(res.json()["resources"]["core"]["remaining"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return CheckOut(id="github", label="GitHub", status="error", detail="Request failed.")
    return CheckOut(
        id="github", label="GitHub", status="ok", detail=f"{remaining} API requests left."
    )


def _revalidation() -> CheckOut:
    label = "Page revalidation"
    if not settings.CACHE_REVALIDATE_SECRET:
        return CheckOut(id="revalidation", label=label, status="not_configured")
    last = cache.last_revalidation
    if last is None:
        return CheckOut(
            id="revalidation",
            label=label,
            status="unverified",
            detail="No publish since this API instance started.",
        )
    at, ok = last
    return CheckOut(
        id="revalidation",
        label=label,
        status="ok" if ok else "error",
        detail=f"Last attempt {at:%Y-%m-%d %H:%M} UTC.",
    )


async def report(db: AsyncSession) -> SystemOut:
    """Run the live checks and describe the rest."""
    checks = [
        CheckOut(id="api", label="API", status="ok", detail="Answering this request."),
        await _database(db),
        await _cache(),
        await _cloudinary(),
        await _github(),
        _revalidation(),
        _configured("gemini", "Gemini", settings.GEMINI_API_KEY),
        _configured("groq", "Groq", settings.GROQ_API_KEY),
        _configured("openrouter", "OpenRouter", settings.OPENROUTER_API_KEY),
        _configured("email", "Email (Resend)", settings.RESEND_API_KEY),
        _configured("google", "Google sign-in", settings.google_configured),
    ]
    return SystemOut(checked_at=utcnow(), checks=checks)
