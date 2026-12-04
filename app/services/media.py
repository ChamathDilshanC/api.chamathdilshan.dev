"""
@file media.py
@description Media library: records of assets uploaded straight to Cloudinary,
validated against what Cloudinary detected, and protected while content uses them.

@author ChamathDilshanC
@created 2026-09-07
@lastModified 2026-12-04
"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import utcnow
from app.integrations import cloudinary
from app.media_specs import MB, MEDIA_SPECS, MediaFacts, MediaReport, MediaSpec, check_media
from app.models import (
    Experience,
    Media,
    Post,
    Project,
    ProjectStudioDraft,
    Section,
    SectionDraft,
    SectionRevision,
    Skill,
)
from app.schemas.entities import MediaOrganizeOut, MediaOut, MediaRegister, MediaUsage
from app.schemas.sections import SECTIONS
from app.security.svg import MAX_SVG_BYTES, svg_problems
from app.services.common import not_found
from app.services.sections import default_section

log = logging.getLogger(__name__)

# The ceiling for any upload, whatever it is for.
UPLOAD_LIMITS: dict[str, tuple[tuple[str, ...], int]] = {
    "image": (("jpg", "png", "webp", "avif", "gif", "svg", "ico", "heic"), 10 * MB),
    "video": (("mp4", "webm", "mov"), 100 * MB),
}


def to_out(row: Media) -> MediaOut:
    return MediaOut.model_validate(
        {
            "id": row.id,
            "publicId": row.public_id,
            "kind": row.kind,
            "url": row.url,
            "poster": cloudinary.video_poster(row.url) if row.kind == "video" else None,
            "format": row.format,
            "width": row.width,
            "height": row.height,
            "bytes": row.bytes,
            "duration": row.duration,
            "alt": row.alt,
            "originalFilename": row.original_filename,
            "createdAt": row.created_at,
        }
    )


def _require_configured() -> None:
    if not settings.cloudinary_configured:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Cloudinary is not configured. Set the CLOUDINARY_* variables on the API.",
        )


def _spec(key: str) -> MediaSpec:
    spec = MEDIA_SPECS.get(key)
    if spec is None:
        raise HTTPException(
            422, detail=f"Unknown media slot: {key}"
        )
    return spec


def signature(subfolder: str | None = None, slot: str | None = None) -> dict[str, object]:
    """Sign one upload. A `slot` decides the folder and limits the formats."""
    _require_configured()
    allowed = None
    if slot:
        spec = _spec(slot)
        subfolder, allowed = spec.folder, ",".join(spec.formats)
    try:
        return cloudinary.upload_signature(subfolder, allowed_formats=allowed)
    except cloudinary.CloudinaryError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def owned(public_id: str) -> bool:
    """Whether an asset sits inside this application's Cloudinary folder."""
    root = settings.CLOUDINARY_FOLDER.strip("/")
    return bool(root) and public_id.startswith(f"{root}/")


def _fresh(info: dict[str, Any]) -> bool:
    """Only a just-uploaded file may be removed for failing validation."""
    try:
        created = datetime.fromisoformat(str(info["created_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return False
    return utcnow() - created < timedelta(hours=1)


async def _inspect(data: MediaRegister, info: dict[str, Any]) -> tuple[MediaFacts, MediaReport]:
    """Judge a file by what Cloudinary detected in it, not by what the browser claimed."""
    facts = MediaFacts(
        kind=data.resource_type,
        format=str(info.get("format") or "").lower(),
        bytes=int(info.get("bytes") or 0),
        width=info.get("width"),
        height=info.get("height"),
        duration=info.get("duration") or data.duration,
    )
    formats, max_bytes = UPLOAD_LIMITS[data.resource_type]
    errors: list[str] = []
    warnings: list[str] = []
    if facts.format not in formats:
        errors.append(f"{facts.format.upper() or 'This file type'} cannot be uploaded.")
    if facts.bytes > max_bytes:
        errors.append(f"The file is larger than {max_bytes // MB} MB.")
    if data.spec and not errors:
        report = check_media(_spec(data.spec), facts)
        errors.extend(report.errors)
        warnings.extend(report.warnings)
    if facts.format == "svg" and not errors:
        try:
            source = await cloudinary.fetch_text(str(info["secure_url"]), MAX_SVG_BYTES)
        except cloudinary.CloudinaryError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
        errors.extend(svg_problems(source))
    return facts, MediaReport(errors, warnings)


async def register(db: AsyncSession, data: MediaRegister) -> MediaOut:
    """Record an upload after proving Cloudinary produced it and it meets the rules.

    Raises:
        HTTPException: 400 for a forged response, 422 when the file breaks a
            mandatory rule (a just-uploaded file is then removed again), 502 when
            Cloudinary cannot be consulted.
    """
    _require_configured()
    if not cloudinary.verify_upload_response(data.public_id, data.version, data.signature):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Upload signature is invalid.")
    if not data.secure_url.startswith(cloudinary.delivery_prefix()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Upload URL is not this account.")

    existing = await db.scalar(select(Media).where(Media.public_id == data.public_id))
    if existing is not None:
        return to_out(existing)

    try:
        info = await cloudinary.resource(data.public_id, data.resource_type)
    except cloudinary.CloudinaryNotFound as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="The upload was not found."
        ) from exc
    except cloudinary.CloudinaryError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    url = str(info.get("secure_url") or "")
    if not url.startswith(cloudinary.delivery_prefix()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Upload URL is not this account.")

    facts, report = await _inspect(data, info)
    if report.errors:
        if owned(data.public_id) and _fresh(info):
            try:
                await cloudinary.destroy(data.public_id, data.resource_type)
            except cloudinary.CloudinaryError:
                log.exception("could not remove rejected upload %s", data.public_id)
        raise HTTPException(
            422,
            detail={"message": " ".join(report.errors), "errors": report.errors},
        )

    row = Media(
        public_id=data.public_id,
        kind=data.resource_type,
        url=url,
        format=facts.format,
        width=facts.width,
        height=facts.height,
        bytes=facts.bytes,
        duration=facts.duration,
        alt=data.alt,
        original_filename=data.original_filename,
    )
    db.add(row)
    await db.commit()
    return to_out(row).model_copy(update={"warnings": report.warnings})


async def list_media(db: AsyncSession, kind: str | None = None) -> list[MediaOut]:
    query = select(Media).order_by(Media.created_at.desc(), Media.id.desc())
    if kind in {"image", "video"}:
        query = query.where(Media.kind == kind)
    return [to_out(r) for r in await db.scalars(query)]


async def get(db: AsyncSession, media_id: int) -> Media:
    row = await db.get(Media, media_id)
    if row is None:
        raise not_found("File")
    return row


async def update_alt(db: AsyncSession, media_id: int, alt: str) -> MediaOut:
    row = await get(db, media_id)
    row.alt = alt
    await db.commit()
    return to_out(row)


@dataclass(frozen=True)
class Reference:
    """One stored document that may point at media."""

    where: str
    label: str
    folder: str
    state: Literal["published", "draft", "history"]
    text: str
    # The public page that shows it, when that is known.
    page: str = ""


def _text(value: object) -> str:
    return json.dumps(value, default=str)


def _page(key: str) -> str:
    """The public route a section appears on, for the inventory."""
    if not key.startswith("v2."):
        return "Current site"
    if key.startswith("v2.home."):
        return "/"
    if key == "v2.about":
        return "/about"
    if key.startswith("v2.page."):
        return f"/{key.rsplit('.', 1)[-1]}"
    if key.startswith("v2.legal."):
        return "/privacy-policy" if key.endswith("privacy") else "/terms-of-use"
    return "All pages"


async def references(db: AsyncSession) -> list[Reference]:
    """Every document that can point at media: live content, drafts and history.

    Built-in default content counts as live for sections never saved, because the
    API serves it.
    """
    found: list[Reference] = []

    def add(
        where: str,
        label: str,
        folder: str,
        value: object,
        state: Literal["published", "draft", "history"] = "published",
        page: str = "",
    ) -> None:
        found.append(Reference(where, label, folder, state, _text(value), page))

    def title(key: str) -> str:
        spec = SECTIONS.get(key)
        return spec.title if spec else key

    stored: set[str] = set()
    for section in await db.scalars(select(Section)):
        stored.add(section.key)
        add(f"section:{section.key}", title(section.key),
            f"sections/{_folder_part(section.key)}", section.data, page=_page(section.key))
    for key in SECTIONS.keys() - stored:
        add(f"section:{key}", title(key), f"sections/{_folder_part(key)}", default_section(key),
            page=_page(key))
    for draft in await db.scalars(select(SectionDraft)):
        add(f"section:{draft.key}", f"{title(draft.key)} (draft)",
            f"sections/{_folder_part(draft.key)}", draft.data, "draft")
    for revision in await db.scalars(select(SectionRevision)):
        add(f"revision:{revision.id}", f"{title(revision.key)} (earlier version)",
            f"sections/{_folder_part(revision.key)}", revision.data, "history")
    for project in await db.scalars(select(Project)):
        add(f"project:{project.id}", project.title, f"projects/{project.id}",
            [project.thumbnail, project.hero, project.gallery, project.seo,
             project.template_config, project.studio_content], page=f"/work/{project.slug}")
    for studio in await db.scalars(select(ProjectStudioDraft)):
        where = f"project:{studio.project_id}" if studio.project_id else f"studio:{studio.id}"
        add(where, "GitHub Studio draft", "studio", [studio.content], "draft")
    for post in await db.scalars(select(Post)):
        add(f"post:{post.id}", post.title, f"journal/{post.id}", [post.cover, post.sections],
            page=f"/thoughts/{post.slug}")
    for skill in await db.scalars(select(Skill)):
        add(f"skill:{skill.id}", skill.name, f"skills/{skill.id}", skill.icon, page="/about")
    for job in await db.scalars(select(Experience)):
        add(f"experience:{job.id}", job.company, f"experience/{job.id}", job.logo,
            page="/about")
    return found


def matching(refs: list[Reference], public_id: str) -> list[MediaUsage]:
    """The documents among `refs` that point at `public_id`, one entry per place."""
    found: dict[tuple[str, str], MediaUsage] = {}
    # Match the id as a whole path, so "shot" does not claim "shot-2".
    pattern = re.compile(rf"(?<![\w-]){re.escape(public_id)}(?![\w/-])")
    for ref in refs:
        if pattern.search(ref.text):
            found.setdefault(
                (ref.where, ref.state),
                MediaUsage(where=ref.where, label=ref.label, state=ref.state),
            )
    return list(found.values())


async def usages(db: AsyncSession, row: Media) -> list[MediaUsage]:
    """Where the asset is used now or in a draft, so it is not deleted from under the site."""
    return [u for u in matching(await references(db), row.public_id) if u.state != "history"]


async def delete_project_assets(db: AsyncSession, project_id: int, assets: object) -> None:
    """Destroy media owned exclusively by a project before deleting the project."""
    encoded_assets = json.dumps(assets, default=str)
    if not encoded_assets:
        return

    for row in await db.scalars(select(Media)):
        if row.public_id not in encoded_assets and row.url not in encoded_assets:
            continue
        used_elsewhere = [
            usage for usage in await usages(db, row)
            if usage.where != f"project:{project_id}"
        ]
        if used_elsewhere:
            continue
        if settings.cloudinary_configured:
            try:
                await cloudinary.destroy(row.public_id, row.kind)
            except cloudinary.CloudinaryError as exc:
                raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
        await db.delete(row)


async def delete(db: AsyncSession, media_id: int, *, force: bool) -> Media:
    row = await get(db, media_id)
    if not force:
        used = await usages(db, row)
        if used:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "message": "This file is still used on the site.",
                    "usages": [u.model_dump(by_alias=True) for u in used],
                },
            )
    if settings.cloudinary_configured:
        try:
            await cloudinary.destroy(row.public_id, row.kind)
        except cloudinary.CloudinaryError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    await db.delete(row)
    await db.commit()
    return row


def _folder_part(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", value).strip("-_")[:80] or "unknown"


def _replace(value: object, old_url: str, new_url: str, old_id: str, new_id: str) -> object:
    if isinstance(value, str):
        return value.replace(old_url, new_url).replace(old_id, new_id)
    if isinstance(value, list):
        return [_replace(item, old_url, new_url, old_id, new_id) for item in value]
    if isinstance(value, dict):
        return {
            key: _replace(item, old_url, new_url, old_id, new_id)
            for key, item in value.items()
        }
    return value


async def organize(db: AsyncSession) -> MediaOrganizeOut:
    """Move registered Cloudinary assets into folders based on their content usage."""
    _require_configured()
    moved = skipped = shared = 0
    failed: list[str] = []
    rows = list(await db.scalars(select(Media).order_by(Media.id)))
    for row in rows:
        documents = await references(db)
        refs = list(dict.fromkeys(
            ref.folder
            for ref in documents
            if ref.state != "history" and matching([ref], row.public_id)
        ))
        if not refs:
            target_folder = "unassigned"
        elif len(refs) > 1:
            target_folder = "shared"
            shared += 1
        else:
            target_folder = refs[0]
        basename = _folder_part(row.public_id.rsplit("/", 1)[-1])
        target = f"{settings.CLOUDINARY_FOLDER.rstrip('/')}/{target_folder}/{basename}-{row.id}"
        if row.public_id == target:
            skipped += 1
            continue
        try:
            result = await cloudinary.rename(row.public_id, target, row.kind)
        except cloudinary.CloudinaryError as exc:
            failed.append(f"{row.id}: {exc}")
            continue
        old_id, old_url = row.public_id, row.url
        new_url = str(result["secure_url"])
        row.public_id = target
        row.url = new_url
        for section_model in (await db.scalars(select(Section))).all():
            section_model.data = cast(
                dict[str, Any],
                _replace(section_model.data, old_url, new_url, old_id, target),
            )
        # Drafts and history must keep pointing at the file in its new place.
        for draft_model in (await db.scalars(select(SectionDraft))).all():
            draft_model.data = cast(
                dict[str, Any],
                _replace(draft_model.data, old_url, new_url, old_id, target),
            )
        for revision_model in (await db.scalars(select(SectionRevision))).all():
            revision_model.data = cast(
                dict[str, Any],
                _replace(revision_model.data, old_url, new_url, old_id, target),
            )
        for project_model in (await db.scalars(select(Project))).all():
            project_model.thumbnail = cast(
                dict[str, Any] | None,
                _replace(project_model.thumbnail, old_url, new_url, old_id, target),
            )
            project_model.hero = cast(
                dict[str, Any] | None,
                _replace(project_model.hero, old_url, new_url, old_id, target),
            )
            project_model.gallery = cast(
                list[dict[str, Any]],
                _replace(project_model.gallery, old_url, new_url, old_id, target),
            )
        for post_model in (await db.scalars(select(Post))).all():
            post_model.cover = cast(
                dict[str, Any] | None,
                _replace(post_model.cover, old_url, new_url, old_id, target),
            )
            post_model.sections = cast(
                list[dict[str, Any]],
                _replace(post_model.sections, old_url, new_url, old_id, target),
            )
        for skill_model in (await db.scalars(select(Skill))).all():
            skill_model.icon = cast(
                str | None,
                _replace(skill_model.icon, old_url, new_url, old_id, target),
            )
        for experience_model in (await db.scalars(select(Experience))).all():
            experience_model.logo = cast(
                str | None,
                _replace(experience_model.logo, old_url, new_url, old_id, target),
            )
        moved += 1
    await db.commit()
    return MediaOrganizeOut(moved=moved, skipped=skipped, shared=shared, failed=failed)
