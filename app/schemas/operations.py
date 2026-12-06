"""
@file operations.py
@description Wire formats for the media inventory, the cleanup workflow and the
system status report.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from app.schemas.common import CamelModel
from app.schemas.entities import MediaUsage

AssetKind = Literal["image", "video", "raw"]
# upload: public delivery. authenticated: protected experience documents, which
# are only reachable through signed, server-side requests.
DeliveryType = Literal["upload", "authenticated"]


class AssetOut(CamelModel):
    public_id: str
    kind: AssetKind
    format: str
    bytes: int
    width: int | None = None
    height: int | None = None
    ratio: str | None = None
    duration: float | None = None
    created_at: str | None = None
    # Empty for authenticated files: their address is never handed out.
    url: str
    delivery_type: DeliveryType = "upload"
    folder: str
    filename: str
    namespace: Literal["v2", "legacy", "external"]
    # Which site shows it now (ignoring earlier versions); none: no live use.
    site: Literal["new", "classic", "both", "none"] = "none"
    tags: list[str] = []
    context: dict[str, str] = {}
    media_id: int | None = None
    usages: list[MediaUsage] = []
    pages: list[str] = []
    shared: bool = False
    # in-use: live; draft: awaiting publish; history: only old versions;
    # unused: no reference found; missing: recorded here but gone from Cloudinary.
    status: Literal["in-use", "draft", "history", "unused", "missing"]


class InventoryTotals(CamelModel):
    count: int
    bytes: int
    unused: int
    unused_bytes: int
    unregistered: int
    missing: int
    # Protected documents (authenticated delivery).
    protected: int = 0
    # Files outside the portfolio-v2 folder, i.e. uploaded for the old site.
    legacy: int = 0
    legacy_bytes: int = 0
    # Legacy files the new site still shows; move or re-upload them first.
    legacy_needed: int = 0
    # Files only the old site's sections use.
    classic_only: int = 0
    classic_only_bytes: int = 0
    # Estimate of what retiring the old site frees: unused, history-only and
    # old-site-only files inside this app's folder. Not a promise; each file is
    # checked again when a cleanup is planned.
    recoverable_bytes: int = 0


class InventoryOut(CamelModel):
    # "database" means Cloudinary could not be listed, so orphans cannot be seen.
    source: Literal["cloudinary", "database"]
    truncated: bool
    generated_at: datetime
    totals: InventoryTotals
    assets: list[AssetOut]


class CleanupPlanIn(CamelModel):
    public_ids: Annotated[list[str], Field(min_length=1, max_length=100)]
    include_history: bool = False


class CleanupItem(CamelModel):
    public_id: str
    kind: AssetKind | None = None
    bytes: int = 0
    eligible: bool
    reasons: list[str] = []


class CleanupPlanOut(CamelModel):
    items: list[CleanupItem]
    eligible: int
    eligible_bytes: int
    # False until MEDIA_CLEANUP_ENABLED is set on the API; plans stay dry runs.
    deletion_enabled: bool
    token: str | None = None
    confirmation: str | None = None


class BackupEntry(CamelModel):
    public_id: str
    bytes: int
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class CleanupExecuteIn(CamelModel):
    token: Annotated[str, Field(max_length=30_000)]
    confirmation: Annotated[str, Field(max_length=60)]
    backup: Annotated[list[BackupEntry], Field(max_length=100)]


class CleanupResult(CamelModel):
    public_id: str
    status: Literal["deleted", "skipped", "failed"]
    reason: str = ""


class CleanupExecuteOut(CamelModel):
    results: list[CleanupResult]
    deleted: int
    freed_bytes: int


class CheckOut(CamelModel):
    id: str
    label: str
    # ok/error: verified just now. unverified: configured, not exercised.
    status: Literal["ok", "error", "unverified", "not_configured"]
    detail: str = ""


class SystemOut(CamelModel):
    checked_at: datetime
    checks: list[CheckOut]


class CacheRefreshOut(CamelModel):
    """Outcome of an admin "refresh caches": `redis` is the API's cache,
    `site` the website's (Next.js) cache. "skipped" means not configured
    here, or a Preview deployment, which never touches production."""

    refreshed_at: datetime
    tags: list[str]
    redis: Literal["ok", "error", "skipped"]
    site: Literal["ok", "error", "skipped"]
