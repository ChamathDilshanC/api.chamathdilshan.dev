"""Redis cache-aside layer with stampede protection and tag invalidation.

Implements CACHING.md §9 and §10. A Redis outage degrades performance only:
every helper falls back to loading straight from the database.

Guarantees, in order of importance:

* **Never stale after an admin save.** `invalidate_tags` deletes every key
  under a tag and bumps the tag's generation counter. A read that started
  loading before the save compares generations before storing, so it cannot
  write the old rows back after the invalidation.
* **Never slower than the database for long.** Every Redis call has a short
  timeout; after a failure this instance skips Redis for `_COOLDOWN_S`.
* **Scoped per deployment.** Keys carry `settings.cache_scope`
  (Vercel's environment), so Preview and Production can share one database
  without touching each other's entries.
* **TLS only when deployed.** A plain `redis://` URL is refused there.
* **Free-plan friendly.** A hit is one command; a miss six; an invalidation
  one plus two per tag.
"""

import asyncio
import json
import logging
import random
import secrets
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings

log = logging.getLogger(__name__)

_redis: Redis | None = None

# (when, succeeded) of this instance's latest frontend revalidation, for the status page.
last_revalidation: tuple[datetime, bool] | None = None

CacheStatus = Literal["HIT", "MISS", "BYPASS"]

# How the latest cached read in this request was answered; public routes copy
# it into an `X-Cache` header, which measures the hit rate at no Redis cost.
cache_status: ContextVar[CacheStatus | None] = ContextVar("cache_status", default=None)

# Seconds for connecting and for each command. Upstash sits in the same region
# as the API (us-east-1 / iad1), where a command takes a few milliseconds.
_TIMEOUT_S = 1.0
# After a Redis error this instance reads the database directly for a while,
# so an outage costs one timeout, not one per request.
_COOLDOWN_S = 30.0
_down_until = 0.0
_clock = time.monotonic
# A loader holds the stampede lock at most this long.
_LOCK_TTL_S = 10
# Waits between checks for another loader's result (about 4.5 s in all).
_WAITS_S = (0.05, 0.1, 0.2, 0.4, 0.8, 1.0, 1.0, 1.0)
_INVALIDATE_ATTEMPTS = 3

_warned_insecure = False


def _url_is_tls(url: str) -> bool:
    return urlsplit(url).scheme == "rediss"


def redis_url_is_tls() -> bool:
    """Whether REDIS_URL uses TLS (`rediss://`). Never exposes the URL itself."""
    return _url_is_tls(settings.REDIS_URL)


def get_redis() -> Redis | None:
    """The shared client, or None when caching is off or unsafe.

    On a deployment a non-TLS URL is refused: the cache stays off rather than
    sending content and the password in clear text.
    """
    global _redis, _warned_insecure
    if not settings.CACHE_ENABLED:
        return None
    if settings.is_deployed and not redis_url_is_tls():
        if not _warned_insecure:
            log.error("REDIS_URL does not use TLS (rediss://); the cache stays off")
            _warned_insecure = True
        return None
    if _redis is None:
        _redis = Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=_TIMEOUT_S,
            socket_timeout=_TIMEOUT_S,
            health_check_interval=30,
        )
    return _redis


def _available() -> Redis | None:
    """The client, unless caching is off or Redis failed moments ago."""
    if _clock() < _down_until:
        return None
    return get_redis()


def _trip(action: str, exc: Exception) -> None:
    """Pause Redis use on this instance. Logs the error class only: messages can
    carry the host name, and the URL carries the password."""
    global _down_until
    _down_until = _clock() + _COOLDOWN_S
    log.warning("cache %s failed (%s); reading the database for %ds",
                action, type(exc).__name__, int(_COOLDOWN_S))


def key(*parts: str) -> str:
    """Namespaced, deployment-scoped cache key. Bump CACHE_NAMESPACE to invalidate everything."""
    return ":".join([settings.CACHE_NAMESPACE, settings.cache_scope, *parts])


def _jitter(ttl: int) -> int:
    """Spread expiry so many keys never die at the same instant."""
    return ttl + random.randint(0, max(1, ttl // 10))  # noqa: S311


def _gen_keys(tags: list[str]) -> list[str]:
    return [key("gen", tag) for tag in tags]


# Stores a loaded value only if no tag's generation moved since loading began.
# Atomic, so an invalidation cannot slip between the check and the write, and
# one command on the bill instead of 2 + 2 per tag.
# KEYS: value key, n generation keys, n tag-set keys.
# ARGV: value, ttl, n, then the n generations read before loading ("" = unset).
STORE_SCRIPT = """
local n = tonumber(ARGV[3])
for i = 1, n do
  if (redis.call('GET', KEYS[1 + i]) or '') ~= ARGV[3 + i] then return 0 end
end
local ttl = tonumber(ARGV[2])
redis.call('SET', KEYS[1], ARGV[1], 'EX', ttl)
for i = 1, n do
  redis.call('SADD', KEYS[1 + n + i], KEYS[1])
  redis.call('EXPIRE', KEYS[1 + n + i], ttl + 3600)
end
return 1
"""


async def _release(redis: Redis, lock: str, token: str) -> None:
    """Free the stampede lock only if this request still owns it."""
    try:
        if await redis.get(lock) == token:
            await redis.delete(lock)
    except RedisError:
        pass


async def get_or_set(
    cache_key: str,
    ttl: int,
    tags: list[str],
    loader: Callable[[], Awaitable[Any]],
) -> Any:
    """Return the cached value, or load it once and cache it under `tags`."""
    redis = _available()
    if redis is None:
        cache_status.set("BYPASS")
        return await loader()

    try:
        hit = await redis.get(cache_key)
    except RedisError as exc:
        _trip("read", exc)
        cache_status.set("BYPASS")
        return await loader()
    if hit is not None:
        cache_status.set("HIT")
        return json.loads(hit)

    cache_status.set("MISS")
    lock = key("lock", cache_key)
    token = secrets.token_hex(8)
    try:
        if not await redis.set(lock, token, nx=True, ex=_LOCK_TTL_S):
            # Another request is loading this key: wait for its result instead
            # of querying the database too (cache stampede).
            for wait in _WAITS_S:
                await asyncio.sleep(wait)
                hit = await redis.get(cache_key)
                if hit is not None:
                    cache_status.set("HIT")
                    return json.loads(hit)
            token = ""  # Gave up waiting; load without owning the lock.

        before = await redis.mget(_gen_keys(tags)) if tags else []
    except RedisError as exc:
        _trip("lock", exc)
        cache_status.set("BYPASS")
        return await loader()

    value = await loader()
    try:
        # An admin save that landed while we loaded bumped a generation: what
        # we read may be the old rows, so serve it once but do not store it.
        stored = await redis.eval(
            STORE_SCRIPT,
            1 + 2 * len(tags),
            cache_key,
            *_gen_keys(tags),
            *(key("tag", tag) for tag in tags),
            json.dumps(value, default=str),
            _jitter(ttl),
            len(tags),
            *(g or "" for g in before),
        )
        if not stored:
            log.info("skipped caching %s: invalidated while loading", cache_key)
    except RedisError as exc:
        _trip("write", exc)
    finally:
        if token:
            await _release(redis, lock, token)
    return value


async def invalidate_tags(*tags: str) -> bool:
    """Delete every cached key registered under the given tags and bump their
    generations. Retried, because the site rebuilds from these keys right
    after; returns False when Redis could not be reached at all (the TTL then
    bounds staleness, and reads on this instance fall back to the database)."""
    redis = get_redis()
    if redis is None or not tags:
        return True
    for attempt in range(1, _INVALIDATE_ATTEMPTS + 1):
        try:
            pipe = redis.pipeline(transaction=False)
            for tag in tags:
                pipe.incr(key("gen", tag))
                pipe.smembers(key("tag", tag))
            results = await pipe.execute()
            keys: set[str] = set()
            for members in results[1::2]:
                keys.update(str(m) for m in members)
            await redis.delete(*keys, *(key("tag", tag) for tag in tags))
            log.info("invalidated %d keys across tags %s", len(keys), list(tags))
            return True
        except RedisError as exc:
            if attempt == _INVALIDATE_ATTEMPTS:
                _trip("invalidation", exc)
                log.error("tag invalidation failed for %s", list(tags))
                return False
            await asyncio.sleep(0.1 * attempt)
    return False


async def revalidate_frontend(tags: list[str], paths: list[str]) -> bool | None:
    """Tell Next.js to drop its Data Cache and Full Route Cache entries.

    Never raises — a failed revalidation must not fail the admin request.
    A Preview deployment never revalidates: the site it would call is the
    production one. (CACHING.md §10.2)

    Returns True when the site accepted the request, False when it refused
    or could not be reached, and None when revalidation is not configured or
    skipped (Preview).
    """
    global last_revalidation
    if not settings.CACHE_REVALIDATE_SECRET or settings.is_vercel_preview:
        return None
    try:
        # The public host may redirect to its canonical www host before the
        # route runs. Follow that redirect so cache invalidation is not
        # silently skipped after an admin mutation.
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
            response = await client.post(
                f"{settings.frontend_revalidation_url}/api/revalidate",
                headers={"x-revalidate-secret": settings.CACHE_REVALIDATE_SECRET},
                json={"tags": tags, "paths": paths},
            )
            if response.is_error:
                log.error(
                    "frontend revalidation rejected with HTTP %s: tags=%s paths=%s",
                    response.status_code,
                    tags,
                    paths,
                )
            response.raise_for_status()
        last_revalidation = (datetime.now(UTC), True)
        return True
    except httpx.HTTPError:
        last_revalidation = (datetime.now(UTC), False)
        log.exception("frontend revalidation failed: tags=%s paths=%s", tags, paths)
        return False


ProbeStatus = Literal["ok", "rejected", "unreachable", "not_configured", "skipped"]


async def probe_revalidation() -> tuple[ProbeStatus, int | None]:
    """Checks that the site accepts this API's revalidation secret, without
    revalidating anything: the request names no tags and no paths, which the
    site's /api/revalidate answers as a no-op. A secret that differs between
    the two Vercel projects shows up here as "rejected" (HTTP 403) instead of
    only after the next publish leaves the site stale.

    Returns the outcome and the HTTP status when one was received. Never
    raises, and never sends anything from a Preview deployment.
    """
    if not settings.CACHE_REVALIDATE_SECRET:
        return "not_configured", None
    if settings.is_vercel_preview:
        return "skipped", None
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
            response = await client.post(
                f"{settings.frontend_revalidation_url}/api/revalidate",
                headers={"x-revalidate-secret": settings.CACHE_REVALIDATE_SECRET},
                json={"tags": [], "paths": []},
            )
    except httpx.HTTPError:
        return "unreachable", None
    if response.status_code == 200:
        return "ok", 200
    if response.status_code in (401, 403):
        return "rejected", response.status_code
    return "unreachable", response.status_code


class FlushResult:
    """What a flush achieved: `redis` False means the tag invalidation failed
    (entries then expire on their TTL); `site` follows revalidate_frontend."""

    __slots__ = ("redis", "site")

    def __init__(self, redis: bool, site: bool | None) -> None:
        self.redis = redis
        self.site = site


async def flush_content(tags: list[str], paths: list[str]) -> FlushResult:
    """The standard post-commit invalidation for an admin mutation. Redis is
    cleared first and awaited, so the site's rebuild that follows reads the
    database, never the old cached copy."""
    redis_ok = await invalidate_tags(*tags)
    site_ok = await revalidate_frontend(tags, paths)
    return FlushResult(redis=redis_ok, site=site_ok)
