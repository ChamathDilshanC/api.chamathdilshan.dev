"""
@file analytics.py
@description Wire formats for first-party, cookieless visitor analytics.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from app.schemas.common import CamelModel

EventKind = Literal["pageview", "engagement", "outbound", "contact"]


class CollectIn(CamelModel):
    """One anonymous event sent by the public site."""

    type: EventKind
    # The route only: no query string, which could carry personal data.
    path: Annotated[str, Field(max_length=300, pattern=r"^/[^?#\s]*$")]
    # A random per-tab id made in the browser; it is hashed before storage.
    session: Annotated[str, Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    referrer: Annotated[str, Field(max_length=500)] = ""
    source: Annotated[str, Field(max_length=60, pattern=r"^[A-Za-z0-9 ._-]*$")] = ""
    target: Annotated[str, Field(max_length=500)] = ""
    duration_ms: Annotated[int | None, Field(ge=0, le=3_600_000)] = None


class Totals(CamelModel):
    visitors: int
    views: int
    sessions: int
    avg_engagement_seconds: float
    project_views: int
    article_views: int
    contact_actions: int
    outbound_clicks: int


class Day(CamelModel):
    day: date
    views: int
    visitors: int
    sessions: int


class Ranked(CamelModel):
    label: str
    count: int


class AnalyticsOut(CamelModel):
    start: date
    end: date
    totals: Totals
    previous: Totals | None = None
    series: list[Day]
    # The same number of days just before the range; None without comparison.
    previous_series: list[Day] | None = None
    top_pages: list[Ranked]
    projects: list[Ranked]
    articles: list[Ranked]
    sources: list[Ranked]
    referrers: list[Ranked]
    devices: list[Ranked]
    browsers: list[Ranked]
    countries: list[Ranked]
    outbound: list[Ranked]
    # The first day any event was recorded; None until the site sends one.
    collecting_since: date | None = None
    retention_days: int
