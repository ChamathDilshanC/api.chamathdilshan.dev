"""
@file test_analytics.py
@description Collection filters, privacy guarantees and the admin report.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.config import settings
from app.core.db import get_sessionmaker, utcnow
from app.models import AnalyticsEvent
from app.services.analytics import browser_of, device_of, local_day, source_of

CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)


def send(client: TestClient, agent: str = CHROME, headers: Any = None, **event: Any) -> Any:
    body = {"type": "pageview", "path": "/", "session": "session-0001", **event}
    return client.post(
        "/api/analytics/collect",
        content=json.dumps(body),
        headers={"Content-Type": "text/plain", "User-Agent": agent, **(headers or {})},
    )


def rows() -> list[AnalyticsEvent]:
    async def load() -> list[AnalyticsEvent]:
        async with get_sessionmaker()() as db:
            return list(await db.scalars(select(AnalyticsEvent).order_by(AnalyticsEvent.id)))

    return asyncio.run(load())


def today() -> str:
    return local_day(utcnow()).isoformat()


def report(client: TestClient, **params: Any) -> Any:
    query = {"start": today(), "end": today(), **params}
    res = client.get("/api/admin/analytics", params=query)
    assert res.status_code == 200, res.text
    return res.json()


def test_a_page_view_is_stored_without_personal_data(client: TestClient) -> None:
    res = send(
        client,
        referrer="https://www.google.com/search?q=private+words",
        headers={"x-vercel-ip-country": "LK", "x-vercel-forwarded-for": "203.0.113.7"},
    )
    assert res.status_code == 204
    (row,) = rows()
    assert (row.source, row.referrer, row.country) == ("search", "google.com", "LK")
    assert (row.device, row.browser) == ("desktop", "Chrome")
    stored = " ".join(str(v) for v in vars(row).values())
    assert "203.0.113.7" not in stored
    assert "private" not in stored
    assert "session-0001" not in stored


def test_bots_repeats_admin_pages_and_opt_outs_are_dropped(client: TestClient) -> None:
    send(client, agent="Googlebot/2.1")
    send(client, agent="")
    send(client, path="/ChamathDilshanC/dashboard")
    send(client, headers={"Sec-GPC": "1"})
    send(client, headers={"DNT": "1"})
    assert rows() == []
    send(client)
    send(client)
    assert len(rows()) == 1


def test_local_traffic_is_ignored_in_production(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert send(client).status_code == 204
    assert rows() == []


def test_foreign_origins_and_bad_events_are_refused(client: TestClient) -> None:
    assert send(client, headers={"Origin": "https://evil.test"}).status_code == 403
    assert send(client, path="/x?email=a@b.c").status_code == 422
    assert send(client, type="nope").status_code == 422
    assert send(client, target="x" * 3000).status_code == 413
    assert rows() == []


def test_collection_is_rate_limited(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ANALYTICS_PER_MINUTE", 2)
    codes = [send(client, path=f"/p{i}").status_code for i in range(3)]
    assert codes == [204, 204, 429]


def test_report_aggregates_real_events(signed_in: TestClient) -> None:
    send(signed_in)
    send(signed_in, path="/work/portfolio")
    send(signed_in, agent=IPHONE, path="/thoughts/hello", session="session-0002")
    send(signed_in, type="engagement", durationMs=30_000)
    send(signed_in, type="outbound", target="https://github.com/ChamathDilshanC?tab=x")
    send(signed_in, type="contact", target="mailto:someone@example.com")
    data = report(signed_in, compare=True)
    assert data["totals"] == {
        "visitors": 2,
        "views": 3,
        "sessions": 2,
        "avgEngagementSeconds": 30.0,
        "projectViews": 1,
        "articleViews": 1,
        "contactActions": 1,
        "outboundClicks": 1,
    }
    assert data["previous"]["views"] == 0
    assert data["series"] == [{"day": today(), "views": 3, "visitors": 2, "sessions": 2}]
    # The comparison covers the same number of days, immediately before.
    yesterday = (local_day(utcnow()) - timedelta(days=1)).isoformat()
    assert data["previousSeries"] == [
        {"day": yesterday, "views": 0, "visitors": 0, "sessions": 0}
    ]
    assert report(signed_in)["previousSeries"] is None
    assert data["outbound"] == [{"label": "github.com/ChamathDilshanC", "count": 1}]
    assert {d["label"] for d in data["devices"]} == {"desktop", "phone"}
    assert rows()[-1].target == "email"


def test_old_events_expire(signed_in: TestClient) -> None:
    send(signed_in)

    async def age() -> None:
        async with get_sessionmaker()() as db:
            old = local_day(utcnow()) - timedelta(days=settings.ANALYTICS_RETENTION_DAYS + 1)
            await db.execute(update(AnalyticsEvent).values(day=old))
            await db.commit()

    asyncio.run(age())
    assert report(signed_in)["collectingSince"] is None
    assert rows() == []


def test_the_collector_removes_expired_events_once_a_day(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import analytics

    send(client)

    async def age() -> None:
        async with get_sessionmaker()() as db:
            old = local_day(utcnow()) - timedelta(days=settings.ANALYTICS_RETENTION_DAYS + 1)
            await db.execute(update(AnalyticsEvent).values(day=old))
            await db.commit()

    asyncio.run(age())
    monkeypatch.setattr(analytics, "_last_prune", None)
    send(client, path="/work")
    assert [row.path for row in rows()] == ["/work"]
    # Within the day, collection does not prune again.
    asyncio.run(age())
    send(client, path="/about")
    assert [row.path for row in rows()] == ["/work", "/about"]


def test_report_is_private_and_bounded(client: TestClient, signed_in: TestClient) -> None:
    wide = {"start": "2000-01-01", "end": today()}
    assert signed_in.get("/api/admin/analytics", params=wide).status_code == 422
    backwards = {"start": today(), "end": "2020-01-01"}
    assert signed_in.get("/api/admin/analytics", params=backwards).status_code == 422
    signed_in.cookies.clear()
    assert client.get("/api/admin/analytics", params=wide).status_code == 401


def test_classification() -> None:
    assert source_of("", "") == "direct"
    assert source_of("lk.linkedin.com", "") == "linkedin"
    assert source_of("google.lk", "") == "search"
    assert source_of("netflix.com", "") == "referral"
    assert source_of("google.com", "Newsletter") == "newsletter"
    assert device_of(IPHONE) == "phone"
    assert browser_of(IPHONE) == "Safari"
