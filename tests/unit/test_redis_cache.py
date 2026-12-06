"""
@file test_redis_cache.py
@description The Redis cache-aside layer against an in-memory Redis: hits and
misses, expiry, tag invalidation, the stale-write guard, stampede protection,
fallback when Redis fails, Preview isolation, TLS enforcement, and the headers
on admin, auth and public responses.

@author ChamathDilshanC
@created 2026-12-06
@lastModified 2026-12-06
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core import cache
from app.core.config import settings
from tests.unit.test_admin import project

PASSWORD = "s3cret-redis-password"


class FakeRedis:
    """The subset of redis.asyncio.Redis the cache uses, held in memory, with a
    clock the tests move by hand and a switch that makes every command fail."""

    def __init__(self) -> None:
        self.now = 1_000.0
        self.data: dict[str, tuple[Any, float | None]] = {}
        self.commands = 0
        self.fail = False
        self.fail_times = 0

    # -- plumbing ---------------------------------------------------------------
    def _tick(self) -> None:
        self.commands += 1
        if self.fail or self.fail_times:
            self.fail_times = max(0, self.fail_times - 1)
            raise RedisConnectionError("Error connecting to redis-host.example:6379")

    def _get(self, k: str) -> Any:
        item = self.data.get(k)
        if item is None:
            return None
        value, expires = item
        if expires is not None and expires <= self.now:
            del self.data[k]
            return None
        return value

    def ttl(self, k: str) -> float | None:
        item = self.data.get(k)
        return None if item is None or item[1] is None else item[1] - self.now

    # -- commands ---------------------------------------------------------------
    async def get(self, k: str) -> Any:
        self._tick()
        return self._get(k)

    async def mget(self, keys: list[str]) -> list[Any]:
        self._tick()
        return [self._get(k) for k in keys]

    async def set(self, k: str, value: Any, nx: bool = False, ex: int | None = None) -> bool:
        self._tick()
        if nx and self._get(k) is not None:
            return False
        self.data[k] = (str(value), self.now + ex if ex else None)
        return True

    async def delete(self, *keys: str) -> int:
        self._tick()
        return sum(self.data.pop(k, None) is not None for k in keys)

    async def ping(self) -> bool:
        self._tick()
        return True

    async def eval(self, script: str, numkeys: int, *args: Any) -> int:
        """Runs cache.STORE_SCRIPT, the only script the cache sends."""
        self._tick()
        assert script == cache.STORE_SCRIPT
        keys, argv = [str(a) for a in args[:numkeys]], [str(a) for a in args[numkeys:]]
        n = int(argv[2])
        gens, tag_keys = keys[1 : 1 + n], keys[1 + n :]
        if any((self._get(g) or "") != argv[3 + i] for i, g in enumerate(gens)):
            return 0
        ttl = int(argv[1])
        self.data[keys[0]] = (argv[0], self.now + ttl)
        for t in tag_keys:
            members = set(self._get(t) or set())
            members.add(keys[0])
            self.data[t] = (members, self.now + ttl + 3600)
        return 1

    def pipeline(self, transaction: bool = False) -> "FakePipeline":
        return FakePipeline(self)

    async def aclose(self) -> None:
        return None


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.ops: list[tuple[str, str]] = []

    def incr(self, k: str) -> None:
        self.ops.append(("incr", k))

    def smembers(self, k: str) -> None:
        self.ops.append(("smembers", k))

    async def execute(self) -> list[Any]:
        out: list[Any] = []
        for op, k in self.ops:
            self.redis._tick()
            if op == "incr":
                value = int(self.redis._get(k) or 0) + 1
                self.redis.data[k] = (str(value), None)
                out.append(value)
            else:
                out.append(set(self.redis._get(k) or set()))
        return out


@pytest.fixture
def redis(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRedis]:
    fake = FakeRedis()
    monkeypatch.setattr(settings, "CACHE_ENABLED", True)
    monkeypatch.setattr(settings, "VERCEL_ENV", "")
    monkeypatch.setattr(settings, "REDIS_URL", "rediss://default:x@cache.invalid:6379")
    monkeypatch.setattr(cache, "_redis", fake)
    monkeypatch.setattr(cache, "_down_until", 0.0)
    monkeypatch.setattr(cache, "_WAITS_S", (0.0,) * 8)
    monkeypatch.setattr(cache, "_clock", lambda: fake.now)
    yield fake


def counting(value: Any) -> tuple[Callable[[], Awaitable[Any]], list[int]]:
    calls: list[int] = []

    async def load() -> Any:
        calls.append(1)
        return value

    return load, calls


# -- cache-aside ------------------------------------------------------------------


async def test_miss_then_hit_loads_once(redis: FakeRedis) -> None:
    load, calls = counting({"title": "A"})
    k = cache.key("content", "all")

    assert await cache.get_or_set(k, 3600, ["content"], load) == {"title": "A"}
    assert cache.cache_status.get() == "MISS"
    assert await cache.get_or_set(k, 3600, ["content"], load) == {"title": "A"}
    assert cache.cache_status.get() == "HIT"
    assert len(calls) == 1


async def test_hit_costs_one_command(redis: FakeRedis) -> None:
    load, _ = counting([1, 2])
    k = cache.key("skills", "list")
    await cache.get_or_set(k, 3600, ["skills"], load)
    before = redis.commands
    await cache.get_or_set(k, 3600, ["skills"], load)
    assert redis.commands - before == 1


async def test_entries_expire_after_their_ttl(redis: FakeRedis) -> None:
    load, calls = counting("x")
    k = cache.key("blog", "list")
    await cache.get_or_set(k, 600, ["blog"], load)
    ttl = redis.ttl(k)
    assert ttl is not None and 600 <= ttl <= 661  # jittered by up to 10 %

    redis.now += 599
    await cache.get_or_set(k, 600, ["blog"], load)
    assert len(calls) == 1
    redis.now += 63
    await cache.get_or_set(k, 600, ["blog"], load)
    assert (len(calls), cache.cache_status.get()) == (2, "MISS")


async def test_invalidation_drops_every_key_under_the_tag(redis: FakeRedis) -> None:
    list_load, list_calls = counting(["p"])
    one_load, one_calls = counting({"slug": "p"})
    other_load, other_calls = counting(["s"])
    await cache.get_or_set(cache.key("projects", "list"), 600, ["projects"], list_load)
    await cache.get_or_set(
        cache.key("project", "p"), 3600, ["projects", "project:p"], one_load
    )
    await cache.get_or_set(cache.key("skills", "list"), 3600, ["skills"], other_load)

    assert await cache.invalidate_tags("projects") is True

    await cache.get_or_set(cache.key("projects", "list"), 600, ["projects"], list_load)
    await cache.get_or_set(
        cache.key("project", "p"), 3600, ["projects", "project:p"], one_load
    )
    await cache.get_or_set(cache.key("skills", "list"), 3600, ["skills"], other_load)
    assert (len(list_calls), len(one_calls), len(other_calls)) == (2, 2, 1)


async def test_a_load_overtaken_by_a_save_is_not_cached(redis: FakeRedis) -> None:
    """An admin save commits and invalidates while a read is still loading the
    old rows: the read may answer with them once, but must not store them."""
    k = cache.key("content", "all")
    loads: list[str] = []

    async def load_then_admin_saves() -> str:
        loads.append("old")
        await cache.invalidate_tags("content")
        return "old"

    assert await cache.get_or_set(k, 3600, ["content"], load_then_admin_saves) == "old"
    assert redis._get(k) is None

    fresh, _ = counting("new")
    assert await cache.get_or_set(k, 3600, ["content"], fresh) == "new"
    assert redis._get(k) == '"new"'


async def test_concurrent_misses_query_the_database_once(redis: FakeRedis) -> None:
    calls: list[int] = []

    async def slow() -> str:
        calls.append(1)
        for _ in range(3):
            await asyncio.sleep(0)
        return "v"

    k = cache.key("posts", "list")
    results = await asyncio.gather(
        *(cache.get_or_set(k, 600, ["blog"], slow) for _ in range(5))
    )
    assert results == ["v"] * 5
    assert len(calls) == 1


async def test_lock_is_released_after_loading(redis: FakeRedis) -> None:
    load, _ = counting("v")
    k = cache.key("skills", "list")
    await cache.get_or_set(k, 3600, ["skills"], load)
    assert redis._get(cache.key("lock", k)) is None


# -- failure -----------------------------------------------------------------------


async def test_redis_failure_falls_back_to_the_database(
    redis: FakeRedis, caplog: pytest.LogCaptureFixture
) -> None:
    load, calls = counting({"ok": True})
    redis.fail = True
    with caplog.at_level(logging.WARNING, logger="app.core.cache"):
        assert await cache.get_or_set(cache.key("content", "all"), 3600, ["content"], load) == {
            "ok": True
        }
    assert cache.cache_status.get() == "BYPASS"
    assert len(calls) == 1
    # Neither the host nor anything from the URL reaches the logs.
    assert "redis-host" not in caplog.text and PASSWORD not in caplog.text


async def test_after_a_failure_redis_is_skipped_then_retried(redis: FakeRedis) -> None:
    load, calls = counting("v")
    k = cache.key("content", "all")
    redis.fail = True
    await cache.get_or_set(k, 3600, ["content"], load)
    redis.fail = False

    used = redis.commands
    await cache.get_or_set(k, 3600, ["content"], load)
    assert redis.commands == used  # cooling down: straight to the database
    assert cache.cache_status.get() == "BYPASS"

    redis.now += cache._COOLDOWN_S + 1
    await cache.get_or_set(k, 3600, ["content"], load)
    assert cache.cache_status.get() == "MISS"
    await cache.get_or_set(k, 3600, ["content"], load)
    assert cache.cache_status.get() == "HIT"
    assert len(calls) == 3


async def test_invalidation_retries_a_failed_attempt(redis: FakeRedis) -> None:
    load, calls = counting("v")
    k = cache.key("content", "all")
    await cache.get_or_set(k, 3600, ["content"], load)
    redis.fail_times = 1
    assert await cache.invalidate_tags("content") is True
    await cache.get_or_set(k, 3600, ["content"], load)
    assert len(calls) == 2


async def test_invalidation_reports_an_outage(redis: FakeRedis) -> None:
    redis.fail = True
    assert await cache.invalidate_tags("content") is False


async def test_invalidation_runs_before_page_revalidation(
    redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []

    async def invalidate(*tags: str) -> bool:
        order.append("redis")
        return True

    async def revalidate(tags: list[str], paths: list[str]) -> None:
        order.append("pages")

    monkeypatch.setattr(cache, "invalidate_tags", invalidate)
    monkeypatch.setattr(cache, "revalidate_frontend", revalidate)
    await cache.flush_content(["content"], ["/"])
    assert order == ["redis", "pages"]


# -- deployment scope and transport --------------------------------------------------


async def test_preview_and_production_keys_never_meet(
    redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "VERCEL_ENV", "production")
    prod_key = cache.key("content", "all")
    prod_load, prod_calls = counting("production")
    await cache.get_or_set(prod_key, 3600, ["content"], prod_load)

    monkeypatch.setattr(settings, "VERCEL_ENV", "preview")
    preview_key = cache.key("content", "all")
    assert preview_key != prod_key and ":preview:" in preview_key
    preview_load, _ = counting("preview")
    assert await cache.get_or_set(preview_key, 3600, ["content"], preview_load) == "preview"
    await cache.invalidate_tags("content")  # a Preview admin save

    monkeypatch.setattr(settings, "VERCEL_ENV", "production")
    assert await cache.get_or_set(prod_key, 3600, ["content"], prod_load) == "production"
    assert cache.cache_status.get() == "HIT" and len(prod_calls) == 1


async def test_preview_never_revalidates_the_production_site(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []
    monkeypatch.setattr(settings, "CACHE_REVALIDATE_SECRET", "test-secret")
    monkeypatch.setattr(settings, "VERCEL_ENV", "preview")
    monkeypatch.setattr(cache.httpx, "AsyncClient", lambda **_: called.append("x"))
    await cache.revalidate_frontend(["content"], ["/"])
    assert called == []


def test_deployments_refuse_redis_without_tls(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "CACHE_ENABLED", True)
    monkeypatch.setattr(settings, "VERCEL_ENV", "production")
    monkeypatch.setattr(cache, "_redis", None)
    monkeypatch.setattr(cache, "_warned_insecure", False)
    monkeypatch.setattr(settings, "REDIS_URL", f"redis://default:{PASSWORD}@example.upstash.io:6379")
    with caplog.at_level(logging.ERROR, logger="app.core.cache"):
        assert cache.get_redis() is None
    assert "TLS" in caplog.text and PASSWORD not in caplog.text and "upstash" not in caplog.text

    monkeypatch.setattr(settings, "REDIS_URL", f"rediss://default:{PASSWORD}@example.upstash.io:6379")
    client = cache.get_redis()
    assert client is not None
    kwargs = client.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] == kwargs["socket_connect_timeout"] == 1.0
    assert client.connection_pool.connection_class.__name__ == "SSLConnection"


def test_cache_off_means_no_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CACHE_ENABLED", False)
    monkeypatch.setattr(cache, "_redis", None)
    assert cache.get_redis() is None


# -- through the API ----------------------------------------------------------------


def test_public_reads_report_hit_and_miss(redis: FakeRedis, client: TestClient) -> None:
    first = client.get("/api/skills")
    second = client.get("/api/skills")
    assert (first.headers["x-cache"], second.headers["x-cache"]) == ("MISS", "HIT")
    assert first.json() == second.json()


def test_public_reads_without_redis_report_bypass(client: TestClient) -> None:
    assert client.get("/api/content").headers["x-cache"] == "BYPASS"


def test_admin_section_save_is_visible_on_the_next_read(
    redis: FakeRedis, signed_in: TestClient
) -> None:
    assert signed_in.get("/api/content").headers["x-cache"] == "MISS"
    assert signed_in.get("/api/content").headers["x-cache"] == "HIT"

    data = signed_in.get("/api/admin/sections/home.pricing").json()["data"]
    data["plans"][0]["price"] = "2499"
    assert signed_in.put("/api/admin/sections/home.pricing", json=data).status_code == 200

    after = signed_in.get("/api/content")
    assert after.headers["x-cache"] == "MISS"
    assert after.json()["sections"]["home.pricing"]["plans"][0]["price"] == "2499"


def test_project_create_update_delete_invalidate(redis: FakeRedis, signed_in: TestClient) -> None:
    assert signed_in.get("/api/projects").json() == []
    assert signed_in.get("/api/projects/aegis-zero").status_code == 404

    created = signed_in.post("/api/admin/projects", json=project()).json()
    assert [p["slug"] for p in signed_in.get("/api/projects").json()] == ["aegis-zero"]
    assert signed_in.get("/api/projects/aegis-zero").status_code == 200

    signed_in.put(f"/api/admin/projects/{created['id']}", json=project(summary="Changed."))
    assert signed_in.get("/api/projects/aegis-zero").json()["summary"] == "Changed."

    signed_in.put(f"/api/admin/projects/{created['id']}", json=project(published=False))
    assert signed_in.get("/api/projects/aegis-zero").status_code == 404
    assert signed_in.get("/api/projects").json() == []

    signed_in.put(f"/api/admin/projects/{created['id']}", json=project())
    assert signed_in.delete(f"/api/admin/projects/{created['id']}").status_code == 204
    assert signed_in.get("/api/projects").json() == []


def test_admin_and_auth_errors_are_never_cacheable(client: TestClient) -> None:
    for path in ("/api/auth/me", "/api/admin/overview", "/api/admin/sections"):
        res = client.get(path)
        assert res.status_code == 401, path
        assert res.headers["cache-control"] == "private, no-store, max-age=0", path
        assert "x-cache" not in res.headers


def test_signed_in_admin_reads_are_never_cacheable(redis: FakeRedis, signed_in: TestClient) -> None:
    res = signed_in.get("/api/admin/sections")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "private, no-store, max-age=0"
    assert "x-cache" not in res.headers
    assert not [k for k in redis.data if ":admin" in k or ":auth" in k or "session" in k]
