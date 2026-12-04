"""
@file media_cleanup.py
@description Media inventory and the guarded cleanup workflow: inventory, dry-run
plan with reference checks, verified backup, typed confirmation, deletion with a
second reference check. Deletion is switched off unless MEDIA_CLEANUP_ENABLED is
set, and never reaches outside this application's Cloudinary folder.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from datetime import datetime, timedelta
from math import gcd
from typing import Any, cast

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import utcnow
from app.integrations import cloudinary
from app.models import Media
from app.schemas.entities import MediaUsage
from app.schemas.operations import (
    AssetKind,
    AssetOut,
    CleanupExecuteIn,
    CleanupExecuteOut,
    CleanupItem,
    CleanupPlanIn,
    CleanupPlanOut,
    CleanupResult,
    InventoryOut,
    InventoryTotals,
)
from app.security.tokens import seal, unseal
from app.services import audit
from app.services.media import Reference, matching, owned, references

SALT = "media-cleanup"
PLAN_TTL_SECONDS = 900
# A file this new may belong to a form that has not been saved yet.
GRACE = timedelta(hours=24)
KINDS: tuple[AssetKind, ...] = ("image", "video", "raw")


def _ratio(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    divisor = gcd(width, height)
    a, b = width // divisor, height // divisor
    return f"{a}:{b}" if max(a, b) <= 50 else f"{width / height:.2f}:1"


def _namespace(public_id: str) -> str:
    if not owned(public_id):
        return "external"
    root = settings.CLOUDINARY_FOLDER.strip("/")
    return "v2" if public_id.startswith(f"{root}/portfolio-v2/") else "legacy"


def _status(usages: list[MediaUsage]) -> str:
    states = {u.state for u in usages}
    for state, name in (("published", "in-use"), ("draft", "draft"), ("history", "history")):
        if state in states:
            return name
    return "unused"


def _asset(
    raw: dict[str, Any], kind: AssetKind, refs: list[Reference], media_id: int | None
) -> AssetOut:
    public_id = str(raw["public_id"])
    usages = matching(refs, public_id)
    live = {u.where for u in usages if u.state != "history"}
    wheres = {u.where for u in usages}
    folder, _, filename = public_id.rpartition("/")
    return AssetOut.model_validate(
        {
            "publicId": public_id,
            "kind": kind,
            "format": str(raw.get("format") or ""),
            "bytes": int(raw.get("bytes") or 0),
            "width": raw.get("width"),
            "height": raw.get("height"),
            "ratio": _ratio(raw.get("width"), raw.get("height")),
            "duration": raw.get("duration"),
            "createdAt": raw.get("created_at"),
            "url": str(raw.get("secure_url") or ""),
            "folder": folder,
            "filename": filename,
            "namespace": _namespace(public_id),
            "mediaId": media_id,
            "usages": usages,
            "pages": sorted({r.page for r in refs if r.page and r.where in wheres}),
            "shared": len(live) > 1,
            "status": _status(usages),
        }
    )


def _from_row(row: Media) -> dict[str, Any]:
    return {
        "public_id": row.public_id,
        "format": row.format,
        "bytes": row.bytes,
        "width": row.width,
        "height": row.height,
        "duration": row.duration,
        "created_at": row.created_at.isoformat(),
        "secure_url": row.url,
    }


async def inventory(db: AsyncSession) -> InventoryOut:
    """Every asset known to Cloudinary (under the app folder) or to the database."""
    refs = await references(db)
    rows = {row.public_id: row for row in await db.scalars(select(Media))}
    assets: dict[str, AssetOut] = {}
    source = "database"
    truncated = False

    if settings.cloudinary_configured:
        prefix = f"{settings.CLOUDINARY_FOLDER.strip('/')}/"
        try:
            for kind in KINDS:
                found, cut = await cloudinary.list_resources(kind, prefix)
                truncated = truncated or cut
                for raw in found:
                    row = rows.get(str(raw["public_id"]))
                    asset = _asset(raw, kind, refs, row.id if row else None)
                    assets[asset.public_id] = asset
            source = "cloudinary"
        except cloudinary.CloudinaryError:
            assets = {}

    for public_id, row in rows.items():
        if public_id in assets:
            continue
        asset = _asset(_from_row(row), cast(AssetKind, row.kind), refs, row.id)
        # Only a complete listing can prove a recorded file is gone.
        if source == "cloudinary" and not truncated and owned(public_id):
            asset = asset.model_copy(update={"status": "missing"})
        assets[public_id] = asset

    ordered = sorted(assets.values(), key=lambda a: (a.folder, a.filename))
    unused = [a for a in ordered if a.status == "unused"]
    totals = InventoryTotals(
        count=len(ordered),
        bytes=sum(a.bytes for a in ordered),
        unused=len(unused),
        unused_bytes=sum(a.bytes for a in unused),
        unregistered=sum(1 for a in ordered if a.media_id is None),
        missing=sum(1 for a in ordered if a.status == "missing"),
    )
    return InventoryOut.model_validate(
        {
            "source": source,
            "truncated": truncated,
            "generatedAt": utcnow(),
            "totals": totals,
            "assets": ordered,
        }
    )


def _protected_prefixes() -> list[str]:
    return [p.strip() for p in settings.MEDIA_CLEANUP_PROTECT.split(",") if p.strip()]


def _blockers(asset: AssetOut | None, public_id: str, include_history: bool) -> list[str]:
    if asset is None:
        return ["Not found in the inventory."]
    reasons: list[str] = []
    if not owned(public_id):
        reasons.append("Outside this application's folder; it may belong to something else.")
    if any(public_id.startswith(prefix) for prefix in _protected_prefixes()):
        reasons.append("Listed as protected on the API.")
    for usage in asset.usages:
        if usage.state == "published":
            reasons.append(f"In use: {usage.label}.")
        elif usage.state == "draft":
            reasons.append(f"Used by a draft: {usage.label}.")
        elif not include_history:
            reasons.append(f"Needed to restore: {usage.label}.")
    if asset.status == "missing":
        reasons.append("Already missing from Cloudinary.")
    if asset.created_at:
        created = datetime.fromisoformat(asset.created_at.replace("Z", "+00:00"))
        if utcnow() - created < GRACE:
            reasons.append("Uploaded in the last 24 hours.")
    return reasons


async def _listed(db: AsyncSession) -> dict[str, AssetOut]:
    listing = await inventory(db)
    if listing.source != "cloudinary":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Cloudinary cannot be listed right now, so nothing can be planned.",
        )
    return {a.public_id: a for a in listing.assets}


def _phrase(count: int) -> str:
    return f"DELETE {count} ASSET{'' if count == 1 else 'S'}"


async def plan(db: AsyncSession, data: CleanupPlanIn) -> CleanupPlanOut:
    """Dry run: say what could be deleted and why the rest cannot. Changes nothing."""
    assets = await _listed(db)
    items: list[CleanupItem] = []
    for public_id in dict.fromkeys(data.public_ids):
        asset = assets.get(public_id)
        reasons = _blockers(asset, public_id, data.include_history)
        items.append(
            CleanupItem(
                public_id=public_id,
                kind=asset.kind if asset else None,
                bytes=asset.bytes if asset else 0,
                eligible=not reasons,
                reasons=reasons,
            )
        )
    chosen = [i for i in items if i.eligible]
    token = None
    if chosen and settings.MEDIA_CLEANUP_ENABLED:
        token = seal(
            SALT,
            {
                "items": [[i.public_id, i.kind, i.bytes] for i in chosen],
                "history": data.include_history,
            },
        )
    return CleanupPlanOut(
        items=items,
        eligible=len(chosen),
        eligible_bytes=sum(i.bytes for i in chosen),
        deletion_enabled=settings.MEDIA_CLEANUP_ENABLED,
        token=token,
        confirmation=_phrase(len(chosen)) if token else None,
    )


async def execute(
    db: AsyncSession, data: CleanupExecuteIn, *, actor: str, ip: str
) -> CleanupExecuteOut:
    """Delete exactly the assets of a fresh plan, re-checking each one first.

    Raises:
        HTTPException: 403 while deletion is disabled, 400 for an expired plan or
            a wrong confirmation, 422 when the backup manifest does not cover the
            plan.
    """
    if not settings.MEDIA_CLEANUP_ENABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Deletion is disabled on the API.")
    sealed = unseal(SALT, data.token, PLAN_TTL_SECONDS)
    if sealed is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="The plan has expired. Run it again."
        )
    items: list[tuple[str, AssetKind, int]] = [(i[0], i[1], i[2]) for i in sealed["items"]]
    if data.confirmation != _phrase(len(items)):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"Type {_phrase(len(items))} to confirm."
        )
    backed_up = {entry.public_id: entry.bytes for entry in data.backup}
    uncovered = [public_id for public_id, _, size in items if backed_up.get(public_id) != size]
    if uncovered:
        raise HTTPException(
            422,
            detail={
                "message": "The backup manifest does not match these files.",
                "publicIds": uncovered,
            },
        )

    assets = await _listed(db)
    results: list[CleanupResult] = []
    freed = 0
    for public_id, kind, size in items:
        asset = assets.get(public_id)
        reasons = _blockers(asset, public_id, bool(sealed["history"]))
        if asset is not None and asset.bytes != size:
            reasons.append("The file changed since the plan was made.")
        if reasons:
            results.append(
                CleanupResult(public_id=public_id, status="skipped", reason=" ".join(reasons))
            )
            continue
        try:
            await cloudinary.destroy(public_id, kind)
        except cloudinary.CloudinaryError as exc:
            results.append(CleanupResult(public_id=public_id, status="failed", reason=str(exc)))
            continue
        row = await db.scalar(select(Media).where(Media.public_id == public_id))
        if row is not None:
            await db.delete(row)
        freed += size
        results.append(CleanupResult(public_id=public_id, status="deleted"))
        # Committed with the record removal, so the trail matches what happened.
        await audit.record(
            db, "media.cleanup", actor=actor, target=public_id, ip=ip, detail={"bytes": size}
        )

    return CleanupExecuteOut(
        results=results,
        deleted=sum(1 for r in results if r.status == "deleted"),
        freed_bytes=freed,
    )
