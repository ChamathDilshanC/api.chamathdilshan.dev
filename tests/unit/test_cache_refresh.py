"""
@file test_cache_refresh.py
@description Cache invalidation end to end: skill saves reach Redis and the
site (with the paths that show skills: home, case studies, JSON-LD, llms.txt),
a revalidation the site refuses or cannot answer never fails a save, the
system check exercises the shared secret without revalidating anything, and
the admin's "refresh caches" clears every public entry for content changed
outside the admin, without ever touching production from a Preview.

@author ChamathDilshanC
@created 2026-12-07
@lastModified 2026-12-08
"""

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import cache
from app.core.config import settings
from app.services import system
from tests.unit.test_redis_cache import FakeRedis, counting, redis  # noqa: F401

SECRET = "test-secret-value-never-logged"


class _Site:
    """Stands in for the website's /api/revalidate."""

    def __init__(self, status: int = 200, fail: bool = False) -> None:
        self.status = status
        self.fail = fail
        self.calls: list[tuple[str, dict[str, str], dict[str, list[str]]]] = []

    def client(self, **_: Any) -> "_Site":
        return self

    async def __aenter__(self) -> "_Site":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def post(
        self, url: str, *, headers: dict[str, str], json: dict[str, list[str]]
    ) -> httpx.Response:
        self.calls.append((url, headers, json))
        if self.fail:
            raise httpx.ConnectError("site unreachable")
        return httpx.Response(self.status, request=httpx.Request("POST", url))


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> _Site:
    fake = _Site()
    monkeypatch.setattr(settings, "CACHE_REVALIDATE_SECRET", SECRET)
    monkeypatch.setattr(settings, "VERCEL_ENV", "")
    monkeypatch.setattr(cache.httpx, "AsyncClient", fake.client)
    return fake


def skill(**overrides: Any) -> dict[str, Any]:
    return {"name": "Rust", "category": "Programming Languages", **overrides}


# -- the shared secret --------------------------------------------------------------


async def test_probe_accepts_a_matching_secret_without_revalidating(site: _Site) -> None:
    assert await cache.probe_revalidation() == ("ok", 200)
    url, headers, body = site.calls[0]
    assert url.endswith("/api/revalidate")
    assert headers == {"x-revalidate-secret": SECRET}
    assert body == {"tags": [], "paths": []}  # names nothing, so nothing is dropped


async def test_probe_reports_a_secret_the_site_refuses(site: _Site) -> None:
    site.status = 403
    assert await cache.probe_revalidation() == ("rejected", 403)


async def test_probe_reports_an_unreachable_site(site: _Site) -> None:
    site.fail = True
    assert await cache.probe_revalidation() == ("unreachable", None)
    site.fail, site.status = False, 502
    assert await cache.probe_revalidation() == ("unreachable", 502)


async def test_probe_without_secret_or_from_preview_sends_nothing(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "CACHE_REVALIDATE_SECRET", "")
    assert await cache.probe_revalidation() == ("not_configured", None)
    monkeypatch.setattr(settings, "CACHE_REVALIDATE_SECRET", SECRET)
    monkeypatch.setattr(settings, "VERCEL_ENV", "preview")
    assert await cache.probe_revalidation() == ("skipped", None)
    assert site.calls == []


async def test_system_check_names_the_mismatch_but_never_the_secret(site: _Site) -> None:
    site.status = 403
    check = await system._revalidation()
    assert check.status == "error"
    assert "HTTP 403" in check.detail and "CACHE_REVALIDATE_SECRET" in check.detail
    assert SECRET not in check.model_dump_json()

    site.status = 200
    assert (await system._revalidation()).status == "ok"


# -- failures never fail a save ----------------------------------------------------


@pytest.mark.parametrize(("status", "fail"), [(403, False), (500, False), (200, True)])
def test_a_refused_or_unreachable_site_never_fails_a_skill_save(
    site: _Site, signed_in: TestClient, status: int, fail: bool
) -> None:
    site.status, site.fail = status, fail
    res = signed_in.post("/api/admin/skills", json=skill())
    assert res.status_code == 201, res.text
    assert [s["name"] for s in signed_in.get("/api/skills").json()] == ["Rust"]
    assert cache.last_revalidation is not None and cache.last_revalidation[1] is False


async def test_flush_reports_each_layer(redis: FakeRedis, site: _Site) -> None:  # noqa: F811
    ok = await cache.flush_content(["skills"], ["/"])
    assert (ok.redis, ok.site) == (True, True)

    redis.fail = True
    site.status = 403
    failed = await cache.flush_content(["skills"], ["/"])
    # The site is still asked to rebuild: a Redis outage sends reads to the
    # database on this instance, and an untouched site would keep the old page.
    assert (failed.redis, failed.site) == (False, False)
    assert len(site.calls) == 2


# -- skills reach every cache that shows them ---------------------------------------


def test_skill_create_update_delete_invalidate_redis_and_the_site(
    redis: FakeRedis, site: _Site, signed_in: TestClient  # noqa: F811
) -> None:
    assert signed_in.get("/api/skills").json() == []
    assert signed_in.get("/api/skills").headers["x-cache"] == "HIT"

    created = signed_in.post("/api/admin/skills", json=skill()).json()
    after_create = signed_in.get("/api/skills")
    assert after_create.headers["x-cache"] == "MISS"
    assert [s["name"] for s in after_create.json()] == ["Rust"]

    signed_in.put(f"/api/admin/skills/{created['id']}", json=skill(name="Rust 2024"))
    assert [s["name"] for s in signed_in.get("/api/skills").json()] == ["Rust 2024"]

    assert signed_in.delete(f"/api/admin/skills/{created['id']}").status_code == 204
    assert signed_in.get("/api/skills").json() == []

    revalidations = [body for _, _, body in site.calls]
    assert len(revalidations) == 3
    for body in revalidations:
        assert body["tags"] == ["skills"]
        assert "/" in body["paths"] and "/llms.txt" in body["paths"]


def test_saving_a_skill_draft_changes_nothing_and_publishing_it_flushes(
    redis: FakeRedis, site: _Site, signed_in: TestClient  # noqa: F811
) -> None:
    made = signed_in.post("/api/admin/skills", json=skill(visible=False, featured=False)).json()
    signed_in.get("/api/skills")
    before = len(site.calls)

    put = signed_in.put(
        f"/api/admin/content/skill/{made['id']}/draft", json=skill(name="Rustlang", visible=True)
    )
    assert put.status_code == 200, put.text
    assert len(site.calls) == before  # a draft is not public: nothing to refresh
    assert signed_in.get("/api/skills").headers["x-cache"] == "HIT"

    assert signed_in.post(f"/api/admin/content/skill/{made['id']}/publish").status_code == 200
    assert [s["name"] for s in signed_in.get("/api/skills").json()] == ["Rustlang"]
    assert site.calls[-1][2]["tags"] == ["skills"]


def test_experience_saves_rebuild_the_home_page_not_the_old_about_url(
    site: _Site, signed_in: TestClient
) -> None:
    entry = {
        "company": "Acme",
        "roles": [{"title": "Engineer", "employmentType": "Full-time", "start": "2024-01"}],
    }
    res = signed_in.post("/api/admin/experience", json=entry)
    assert res.status_code == 201, res.text
    _, _, body = site.calls[-1]
    assert body == {"tags": ["experience"], "paths": ["/"]}


# -- refresh caches (content changed outside the admin) ------------------------------


def test_refresh_requires_an_admin(client: TestClient) -> None:
    assert client.post("/api/admin/system/cache/refresh").status_code == 401


def test_refresh_clears_every_public_entry_and_rebuilds_the_site(
    redis: FakeRedis, site: _Site, signed_in: TestClient  # noqa: F811
) -> None:
    for path in ("/api/content", "/api/skills", "/api/projects", "/api/posts", "/api/experience"):
        signed_in.get(path)
        assert signed_in.get(path).headers["x-cache"] == "HIT", path

    res = signed_in.post("/api/admin/system/cache/refresh")
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["redis"], out["site"]) == ("ok", "ok")
    assert set(out["tags"]) == {
        "content", "projects", "blog", "skills", "experience", "credentials"
    }

    for path in ("/api/content", "/api/skills", "/api/projects", "/api/posts", "/api/experience"):
        assert signed_in.get(path).headers["x-cache"] == "MISS", path

    _, headers, body = site.calls[-1]
    assert headers == {"x-revalidate-secret": SECRET}
    assert set(body["tags"]) == set(out["tags"])
    assert {"/", "/work", "/thoughts", "/llms.txt"} <= set(body["paths"])

    logs = signed_in.get("/api/admin/audit-logs").json()
    assert logs[0]["action"] == "cache.refresh"
    assert SECRET not in res.text and SECRET not in str(logs[0])


def test_refresh_reports_a_refused_site(
    redis: FakeRedis, site: _Site, signed_in: TestClient  # noqa: F811
) -> None:
    site.status = 403
    out = signed_in.post("/api/admin/system/cache/refresh").json()
    assert (out["redis"], out["site"]) == ("ok", "error")


def test_refresh_from_preview_never_touches_production(
    site: _Site, signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "VERCEL_ENV", "preview")
    out = signed_in.post("/api/admin/system/cache/refresh").json()
    assert out["site"] == "skipped"
    assert site.calls == []


async def test_every_cached_public_read_is_reached_by_a_refresh_tag(
    redis: FakeRedis,  # noqa: F811
) -> None:
    # Whatever tag a public read registers, a refresh drops it.
    loads = []
    for tag in system.ALL_CONTENT_TAGS:
        load, calls = counting(tag)
        await cache.get_or_set(cache.key(tag, "x"), 3600, [tag], load)
        loads.append((tag, load, calls))
    await cache.invalidate_tags(*system.ALL_CONTENT_TAGS)
    for tag, load, calls in loads:
        await cache.get_or_set(cache.key(tag, "x"), 3600, [tag], load)
        assert len(calls) == 2, tag
