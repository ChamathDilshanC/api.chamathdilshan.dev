"""Editable site sections: read with defaults, validate, save, invalidate."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import flush_content, get_or_set, key
from app.core.config import settings
from app.core.db import utcnow
from app.models import Section, SectionDraft, SectionRevision
from app.schemas.entities import RevisionOut, SectionDetail, SectionSummary
from app.schemas.sections import SECTIONS, SectionSpec
from app.services.common import conflict, dump, not_found

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"
SEED_FILE = SEED_DIR / "content.json"
# Defaults of the editorial (v2) sections, exported from the frontend's fixtures.
EDITORIAL_SEED_FILE = SEED_DIR / "v2.json"
PUBLIC_PATHS = [
    "/", "/about", "/projects", "/blog", "/contact",
    "/work", "/thoughts", "/credentials", "/privacy-policy", "/terms-of-use", "/llms.txt",
]
# Every cache tag the API and the site share (cache-tags.ts on the site). Each
# public Redis entry is registered under at least one of them, and every site
# page that reads the API fetches with them, so flushing these reaches all of it.
ALL_CONTENT_TAGS = ["content", "projects", "blog", "skills", "experience", "credentials"]
# Published versions kept per section.
MAX_REVISIONS = 30


@lru_cache
def seed() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    editorial = json.loads(EDITORIAL_SEED_FILE.read_text(encoding="utf-8"))
    return {**data, "sections": {**data.get("sections", {}), **editorial["sections"]}}


def default_section(key_: str) -> dict[str, Any]:
    """The seed content for a section, so a fresh database still renders and edits."""
    value = seed().get("sections", {}).get(key_)
    return dict(value) if isinstance(value, dict) else {}


def _read_data(key_: str, data: dict[str, Any]) -> dict[str, Any]:
    # Normalize legacy Toolbox photos without changing stored data on a read.
    if key_ == "about.toolbox":
        result: dict[str, Any] = dump(SECTIONS[key_].model.model_validate(data))
        return result
    return data


async def _stored(db: AsyncSession) -> dict[str, Section]:
    rows = await db.scalars(select(Section))
    return {row.key: row for row in rows}


def _spec(key_: str) -> SectionSpec:
    spec = SECTIONS.get(key_)
    if spec is None:
        raise not_found("Section")
    return spec


def _validate(spec: SectionSpec, data: dict[str, Any]) -> dict[str, Any]:
    """Raises pydantic.ValidationError."""
    clean: dict[str, Any] = dump(spec.model.model_validate(data))
    return clean


async def list_sections(db: AsyncSession) -> list[SectionSummary]:
    stored = await _stored(db)
    drafts = set(await db.scalars(select(SectionDraft.key)))
    return [
        SectionSummary(
            key=spec.key,
            title=spec.title,
            group=spec.group,
            description=spec.description,
            updated_at=stored[spec.key].updated_at if spec.key in stored else None,
            has_draft=spec.key in drafts,
        )
        for spec in SECTIONS.values()
    ]


async def get_section(db: AsyncSession, key_: str) -> SectionDetail:
    spec = _spec(key_)
    row = await db.get(Section, key_)
    draft = await db.get(SectionDraft, key_)
    return SectionDetail(
        key=spec.key,
        title=spec.title,
        group=spec.group,
        description=spec.description,
        updated_at=row.updated_at if row else None,
        has_draft=draft is not None,
        data=_read_data(key_, row.data if row else default_section(key_)),
        schema_=spec.model.model_json_schema(by_alias=True),
        draft=_read_data(key_, draft.data) if draft else None,
        draft_updated_at=draft.updated_at if draft else None,
    )


async def publish_version(db: AsyncSession, key_: str, clean: dict[str, Any], actor: str) -> None:
    """Make `clean` the live version and remember it. The caller commits."""
    row = await db.get(Section, key_)
    if row is None:
        # Keep the defaults that were live until now, so the first publish can be undone.
        original = default_section(key_)
        if original:
            db.add(SectionRevision(key=key_, data=original, actor="default content"))
            await db.flush()
        db.add(Section(key=key_, data=clean, updated_at=utcnow()))
    else:
        row.data = clean
        row.updated_at = utcnow()
    db.add(SectionRevision(key=key_, data=clean, actor=actor))
    await db.flush()
    keep = list(
        await db.scalars(
            select(SectionRevision.id)
            .where(SectionRevision.key == key_)
            .order_by(SectionRevision.id.desc())
            .limit(MAX_REVISIONS)
        )
    )
    await db.execute(
        delete(SectionRevision).where(
            SectionRevision.key == key_, SectionRevision.id.not_in(keep)
        )
    )


async def save_section(
    db: AsyncSession, key_: str, data: dict[str, Any], actor: str = ""
) -> SectionDetail:
    """Validate and publish immediately. Raises pydantic.ValidationError."""
    spec = _spec(key_)
    await publish_version(db, key_, _validate(spec, data), actor)
    await db.commit()
    await flush_content(tags=["content"], paths=PUBLIC_PATHS)
    return await get_section(db, key_)


async def save_draft(db: AsyncSession, key_: str, data: dict[str, Any]) -> SectionDetail:
    """Validate and keep as a draft; the public site is not touched."""
    clean = _validate(_spec(key_), data)
    row = await db.get(SectionDraft, key_)
    if row is None:
        db.add(SectionDraft(key=key_, data=clean, updated_at=utcnow()))
    else:
        row.data = clean
        row.updated_at = utcnow()
    await db.commit()
    return await get_section(db, key_)


async def discard_draft(db: AsyncSession, key_: str) -> SectionDetail:
    _spec(key_)
    await db.execute(delete(SectionDraft).where(SectionDraft.key == key_))
    await db.commit()
    return await get_section(db, key_)


async def publish_draft(db: AsyncSession, key_: str, actor: str) -> SectionDetail:
    """Publish the stored draft. The draft is re-validated against today's schema."""
    spec = _spec(key_)
    draft = await db.get(SectionDraft, key_)
    if draft is None:
        raise conflict("There is no draft to publish.")
    await publish_version(db, key_, _validate(spec, draft.data), actor)
    await db.delete(draft)
    await db.commit()
    await flush_content(tags=["content"], paths=PUBLIC_PATHS)
    return await get_section(db, key_)


async def revisions(db: AsyncSession, key_: str) -> list[RevisionOut]:
    _spec(key_)
    rows = await db.scalars(
        select(SectionRevision)
        .where(SectionRevision.key == key_)
        .order_by(SectionRevision.id.desc())
    )
    return [
        RevisionOut(id=r.id, created_at=r.created_at, actor=r.actor, data=r.data) for r in rows
    ]


async def restore_revision(db: AsyncSession, key_: str, revision_id: int) -> SectionDetail:
    """Copy an old version into the draft, so it is reviewed before going live."""
    _spec(key_)
    revision = await db.get(SectionRevision, revision_id)
    if revision is None or revision.key != key_:
        raise not_found("Version")
    return await save_draft(db, key_, revision.data)


async def _all_sections(db: AsyncSession) -> dict[str, Any]:
    stored = await _stored(db)
    sections: dict[str, Any] = {}
    for spec in SECTIONS.values():
        row = stored.get(spec.key)
        sections[spec.key] = _read_data(spec.key, row.data if row else default_section(spec.key))
    return {"sections": sections}


def _with_contact_email(sections: dict[str, Any]) -> dict[str, Any]:
    site = sections.get("site", {})
    return {"sections": {**sections, "site": {**site, "email": settings.PUBLIC_CONTACT_EMAIL}}}


async def public_content(db: AsyncSession) -> dict[str, Any]:
    async def load() -> dict[str, Any]:
        return await _all_sections(db)

    result: dict[str, Any] = await get_or_set(key("content", "all"), 3600, ["content"], load)
    return _with_contact_email(result.get("sections", {}))


async def preview_content(db: AsyncSession) -> dict[str, Any]:
    """Published content with every draft laid over it. Never cached."""
    sections = (await _all_sections(db))["sections"]
    for draft in await db.scalars(select(SectionDraft)):
        if draft.key in SECTIONS:
            sections[draft.key] = _read_data(draft.key, draft.data)
    return _with_contact_email(sections)
