"""
@file operations.py
@description Wire formats for the media inventory, the cleanup workflow and the
system status report.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from app.schemas.common import CamelModel
from app.schemas.entities import MediaUsage

AssetKind = Literal["image", "video", "raw"]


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
    url: str
    folder: str
    filename: str
    namespace: Literal["v2", "legacy", "external"]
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
