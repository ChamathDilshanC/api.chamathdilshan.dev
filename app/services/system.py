"""
@file system.py
@description Health of the services the site depends on. A check says "ok" only
when it was exercised just now; a present-but-unused key is "unverified". Details
never include credentials, addresses or raw error text. Also the admin's
"refresh caches" action, for content changed outside the admin.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-07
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
from app.schemas.operations import CacheRefreshOut, CheckOut, SystemOut
from app.services import sections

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


async def _revalidation() -> CheckOut:
    """Exercises the secret: a no-op request the site answers 200 only when
    its CACHE_REVALIDATE_SECRET matches this API's."""
    label = "Page revalidation"
    outcome, status_code = await cache.probe_revalidation()
    if outcome == "not_configured":
        return CheckOut(id="revalidation", label=label, status="not_configured")
    if outcome == "skipped":
        return CheckOut(
            id="revalidation",
            label=label,
            status="unverified",
            detail="Preview deployments never revalidate the production site.",
        )
    if outcome == "ok":
        last = cache.last_revalidation
        since = (
            f" Last publish {last[0]:%Y-%m-%d %H:%M} UTC {'succeeded' if last[1] else 'failed'}."
            if last
            else ""
        )
        return CheckOut(
            id="revalidation",
            label=label,
            status="ok",
            detail=f"The site accepted the secret.{since}",
        )
    if outcome == "rejected":
        return CheckOut(
            id="revalidation",
            label=label,
            status="error",
            detail=(
                f"The site refused the secret (HTTP {status_code}). CACHE_REVALIDATE_SECRET "
                "must be identical on the API and the website projects."
            ),
        )
    code = f" (HTTP {status_code})" if status_code else ""
    return CheckOut(
        id="revalidation", label=label, status="error", detail=f"The site did not answer{code}."
    )


# Every cache tag the API and the site share (cache-tags.ts on the site). Each
# public Redis entry is registered under at least one of them, and every site
# page that reads the API fetches with them, so flushing these reaches all of it.
ALL_CONTENT_TAGS = ["content", "projects", "blog", "skills", "experience"]


async def refresh_caches() -> CacheRefreshOut:
    """Drops every public cache entry in Redis and on the site, then lets
    the site rebuild its main pages. For content changed outside the admin
    (a script, a restored backup, SQL), which no save has invalidated.
    Content itself is not touched."""
    paths = [*sections.PUBLIC_PATHS, "/llms.txt"]
    result = await cache.flush_content(tags=ALL_CONTENT_TAGS, paths=paths)
    redis_on = cache.get_redis() is not None
    return CacheRefreshOut(
        refreshed_at=utcnow(),
        tags=ALL_CONTENT_TAGS,
        redis=("ok" if result.redis else "error") if redis_on else "skipped",
        site="skipped" if result.site is None else ("ok" if result.site else "error"),
    )


async def report(db: AsyncSession) -> SystemOut:
    """Run the live checks and describe the rest."""
    checks = [
        CheckOut(id="api", label="API", status="ok", detail="Answering this request."),
        await _database(db),
        await _cache(),
        await _cloudinary(),
        await _github(),
        await _revalidation(),
        _configured("gemini", "Gemini", settings.GEMINI_API_KEY),
        _configured("groq", "Groq", settings.GROQ_API_KEY),
        _configured("openrouter", "OpenRouter", settings.OPENROUTER_API_KEY),
        _configured("email", "Email (Resend)", settings.RESEND_API_KEY),
        _configured("google", "Google sign-in", settings.google_configured),
    ]
    return SystemOut(checked_at=utcnow(), checks=checks)
