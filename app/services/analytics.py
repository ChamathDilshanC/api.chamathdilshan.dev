"""
@file analytics.py
@description First-party visitor analytics without cookies or stored addresses.
A visitor is a keyed hash of day, address and browser, so it cannot be reversed
and changes every day: "unique visitors" are daily uniques, and returning
visitors are deliberately not recognised.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

import hashlib
import hmac
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import utcnow
from app.models import AnalyticsEvent
from app.schemas.analytics import AnalyticsOut, CollectIn, Day, Ranked, Totals
from app.security.tokens import session_secret

# Repeats of the same event inside this window are one event (reloads, double taps).
DEDUPE = timedelta(seconds=10)
# Expired events are also removed by the collector, at most this often, so the
# retention promise holds even when nobody opens the report.
PRUNE_EVERY = timedelta(hours=24)
_last_prune: datetime | None = None
TOP = 10

_BOTS = re.compile(
    r"bot|crawl|spider|slurp|headless|lighthouse|pagespeed|preview|monitor|uptime|"
    r"curl|wget|python|httpx|axios|java/|go-http|facebookexternalhit|embedly|scrapy",
    re.IGNORECASE,
)
_SOURCES = (
    ("search", ("google.", "bing.com", "duckduckgo.com", "yahoo.", "yandex.", "baidu.com")),
    ("github", ("github.com", "github.io")),
    ("linkedin", ("linkedin.com", "lnkd.in")),
    ("x", ("x.com", "twitter.com", "t.co")),
    ("youtube", ("youtube.com", "youtu.be")),
    ("facebook", ("facebook.com", "fb.me")),
    ("instagram", ("instagram.com",)),
)
_LOCAL = {"localhost", "127.0.0.1", "[::1]", "::1"}


def is_bot(user_agent: str) -> bool:
    return not user_agent or bool(_BOTS.search(user_agent))


def device_of(user_agent: str) -> str:
    if re.search(r"iPad|Tablet", user_agent) or (
        "Android" in user_agent and "Mobile" not in user_agent
    ):
        return "tablet"
    return "phone" if re.search(r"Mobi|iPhone|Android", user_agent) else "desktop"


def browser_of(user_agent: str) -> str:
    # Order matters: most browsers also claim to be Chrome or Safari.
    for marker, name in (
        ("Edg", "Edge"),
        ("OPR", "Opera"),
        ("SamsungBrowser", "Samsung Internet"),
        ("Firefox", "Firefox"),
        ("FxiOS", "Firefox"),
        ("CriOS", "Chrome"),
        ("Chrome", "Chrome"),
        ("Safari", "Safari"),
    ):
        if marker in user_agent:
            return name
    return "Other"


def _host(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host.removeprefix("www.")[:200]


def source_of(host: str, campaign: str) -> str:
    if campaign:
        return campaign.lower()
    if not host:
        return "direct"
    for name, domains in _SOURCES:
        for domain in domains:
            exact = host == domain or host.endswith(f".{domain}")
            if exact or (domain.endswith(".") and host.startswith(domain)):
                return name
    return "referral"


def _target(value: str) -> str:
    """Where a click went, without query strings or mail addresses."""
    if value.startswith("mailto:"):
        return "email"
    host = _host(value)
    if not host:
        return ""
    path = urlsplit(value).path.rstrip("/")
    return f"{host}{path}"[:300]


def _digest(*parts: str) -> str:
    key = session_secret().encode()
    return hmac.new(key, "|".join(["analytics", *parts]).encode(), hashlib.sha256).hexdigest()[:32]


def local_day(at: datetime) -> date:
    """The calendar day where the owner lives."""
    return (at + timedelta(minutes=settings.ANALYTICS_UTC_OFFSET_MINUTES)).date()


def ignored(path: str, origin: str) -> bool:
    """Admin screens, API routes and (in production) local development."""
    if path.startswith(("/ChamathDilshanC", "/api")):
        return True
    return settings.is_production and (urlsplit(origin).hostname or "") in _LOCAL


async def record(
    db: AsyncSession, data: CollectIn, *, ip: str, user_agent: str, country: str, origin: str
) -> bool:
    """Store one event unless it is a bot, a repeat or admin traffic.

    Returns:
        True when a row was written.
    """
    if is_bot(user_agent) or ignored(data.path, origin):
        return False
    now = utcnow()
    day = local_day(now)
    visitor = _digest(day.isoformat(), ip, user_agent)
    session = _digest(day.isoformat(), data.session)
    target = _target(data.target) if data.type in {"outbound", "contact"} else ""

    if data.type != "engagement":
        repeat = await db.scalar(
            select(AnalyticsEvent.id)
            .where(
                AnalyticsEvent.visitor == visitor,
                AnalyticsEvent.at > now - DEDUPE,
                AnalyticsEvent.kind == data.type,
                AnalyticsEvent.path == data.path,
                AnalyticsEvent.target == target,
            )
            .limit(1)
        )
        if repeat is not None:
            return False

    referrer = _host(data.referrer)
    if referrer == _host(origin) or referrer in _LOCAL:
        referrer = ""
    db.add(
        AnalyticsEvent(
            at=now,
            day=day,
            kind=data.type,
            path=data.path,
            visitor=visitor,
            session=session,
            referrer=referrer,
            source=source_of(referrer, data.source) if data.type == "pageview" else "",
            device=device_of(user_agent),
            browser=browser_of(user_agent),
            country=country if re.fullmatch(r"[A-Z]{2}", country) else "",
            target=target,
            duration_ms=data.duration_ms if data.type == "engagement" else None,
        )
    )
    await db.commit()
    await _prune_if_due(db, now)
    return True


async def _prune_if_due(db: AsyncSession, now: datetime) -> None:
    global _last_prune
    if _last_prune is not None and now - _last_prune < PRUNE_EVERY:
        return
    _last_prune = now
    await prune(db)


def _between(start: date, end: date, kind: str) -> list[ColumnElement[bool]]:
    return [AnalyticsEvent.day >= start, AnalyticsEvent.day <= end, AnalyticsEvent.kind == kind]


async def _count(db: AsyncSession, what: Any, where: list[ColumnElement[bool]]) -> int:
    return int(await db.scalar(select(what).select_from(AnalyticsEvent).where(*where)) or 0)


async def _totals(db: AsyncSession, start: date, end: date) -> Totals:
    views = _between(start, end, "pageview")
    time = _between(start, end, "engagement")
    total_ms = await _count(db, func.sum(AnalyticsEvent.duration_ms), time)
    timed = await _count(db, func.count(AnalyticsEvent.session.distinct()), time)
    return Totals(
        visitors=await _count(db, func.count(AnalyticsEvent.visitor.distinct()), views),
        views=await _count(db, func.count(), views),
        sessions=await _count(db, func.count(AnalyticsEvent.session.distinct()), views),
        avg_engagement_seconds=round(total_ms / timed / 1000, 1) if timed else 0.0,
        project_views=await _count(
            db, func.count(), [*views, AnalyticsEvent.path.like("/work/%")]
        ),
        article_views=await _count(
            db, func.count(), [*views, AnalyticsEvent.path.like("/thoughts/%")]
        ),
        contact_actions=await _count(db, func.count(), _between(start, end, "contact")),
        outbound_clicks=await _count(db, func.count(), _between(start, end, "outbound")),
    )


async def _top(
    db: AsyncSession, column: Any, where: list[ColumnElement[bool]], limit: int = TOP
) -> list[Ranked]:
    count = func.count().label("n")
    rows = await db.execute(
        select(column, count)
        .where(*where, column != "")
        .group_by(column)
        .order_by(count.desc(), column)
        .limit(limit)
    )
    return [Ranked(label=str(label), count=int(n)) for label, n in rows.all()]


async def _series(db: AsyncSession, start: date, end: date) -> list[Day]:
    rows = await db.execute(
        select(
            AnalyticsEvent.day,
            func.count(),
            func.count(AnalyticsEvent.visitor.distinct()),
            func.count(AnalyticsEvent.session.distinct()),
        )
        .where(*_between(start, end, "pageview"))
        .group_by(AnalyticsEvent.day)
    )
    found = {row[0]: row for row in rows.all()}
    series: list[Day] = []
    day = start
    while day <= end:
        row = found.get(day)
        series.append(
            Day(
                day=day,
                views=int(row[1]) if row else 0,
                visitors=int(row[2]) if row else 0,
                sessions=int(row[3]) if row else 0,
            )
        )
        day += timedelta(days=1)
    return series


async def prune(db: AsyncSession) -> None:
    """Drop events older than the retention window."""
    limit = local_day(utcnow()) - timedelta(days=settings.ANALYTICS_RETENTION_DAYS)
    await db.execute(delete(AnalyticsEvent).where(AnalyticsEvent.day < limit))
    await db.commit()


async def report(db: AsyncSession, start: date, end: date, *, compare: bool) -> AnalyticsOut:
    """Aggregate recorded events for an inclusive date range."""
    await prune(db)
    views = _between(start, end, "pageview")
    previous = previous_series = None
    if compare:
        length = end - start + timedelta(days=1)
        previous = await _totals(db, start - length, end - length)
        previous_series = await _series(db, start - length, end - length)
    return AnalyticsOut(
        start=start,
        end=end,
        totals=await _totals(db, start, end),
        previous=previous,
        series=await _series(db, start, end),
        previous_series=previous_series,
        top_pages=await _top(db, AnalyticsEvent.path, views),
        projects=await _top(
            db, AnalyticsEvent.path, [*views, AnalyticsEvent.path.like("/work/%")]
        ),
        articles=await _top(
            db, AnalyticsEvent.path, [*views, AnalyticsEvent.path.like("/thoughts/%")]
        ),
        sources=await _top(db, AnalyticsEvent.source, views),
        referrers=await _top(db, AnalyticsEvent.referrer, views),
        devices=await _top(db, AnalyticsEvent.device, views),
        browsers=await _top(db, AnalyticsEvent.browser, views),
        countries=await _top(db, AnalyticsEvent.country, views),
        outbound=await _top(db, AnalyticsEvent.target, _between(start, end, "outbound")),
        collecting_since=await db.scalar(select(func.min(AnalyticsEvent.day))),
        retention_days=settings.ANALYTICS_RETENTION_DAYS,
    )
