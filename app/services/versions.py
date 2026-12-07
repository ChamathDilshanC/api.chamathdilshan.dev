"""
@file versions.py
@description Draft and publishing workflow for projects, articles, experience,
skills and credentials. A draft is stored beside the live row, so visitors keep seeing the
published version until the owner publishes. Every published version is kept
(up to a limit) and can be copied back into the draft.

Visibility is changed only by publishing, unpublishing and archiving; a draft
never carries it.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-08
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import utcnow
from app.models import ContentDraft, ContentRevision, Credential, Experience, Post, Project, Skill
from app.schemas.common import CamelModel
from app.schemas.entities import (
    ContentDraftSummary,
    ContentState,
    CredentialIn,
    ExperienceIn,
    PostIn,
    ProjectIn,
    RevisionOut,
    SkillIn,
)
from app.services import credentials, experience, posts, projects, skills
from app.services.common import conflict, dump, not_found

KindName = Literal["project", "post", "experience", "skill", "credential"]

# Published versions kept per item.
MAX_REVISIONS = 30
BASELINE_ACTOR = "previous version"


@dataclass(frozen=True)
class Kind:
    model: type[Any]
    schema: type[CamelModel]
    noun: str
    out: Callable[[Any], CamelModel]
    write: Callable[[AsyncSession, Any, Any], Awaitable[None]]
    flush: Callable[[str, Any], Awaitable[None]]
    # Forced while a draft is validated; these keys are never stored in a draft.
    drafting: dict[str, Any] = field(default_factory=dict)
    # Forced when a draft goes live.
    publishing: dict[str, Any] = field(default_factory=dict)


async def _write_experience(_: AsyncSession, row: Any, data: Any) -> None:
    experience.write(row, data)


async def _write_credential(_: AsyncSession, row: Any, data: Any) -> None:
    credentials.write(row, data)


async def _write_skill(db: AsyncSession, row: Any, data: Any) -> None:
    # Publishing a draft renames a skill too: same uniqueness rule as a save.
    await skills.ensure_unique_name(db, data.name, exclude_id=row.id)
    skills.write(row, data)


async def _flush_project(old_slug: str, row: Any) -> None:
    await projects.flush(old_slug or row.slug, row.slug)


async def _flush_post(old_slug: str, row: Any) -> None:
    await posts.flush(old_slug or row.slug, row.slug)


async def _flush_experience(_: str, __: Any) -> None:
    await experience.flush()


async def _flush_skill(_: str, __: Any) -> None:
    await skills.flush()


async def _flush_credential(_: str, __: Any) -> None:
    await credentials.flush()


KINDS: dict[str, Kind] = {
    "project": Kind(
        Project, ProjectIn, "Project", projects.to_out, projects.write, _flush_project,
        drafting={"published": False, "archived": False},
        publishing={"published": True, "archived": False},
    ),
    "post": Kind(
        Post, PostIn, "Article", posts.to_out, posts.write, _flush_post,
        drafting={"published": False}, publishing={"published": True},
    ),
    "experience": Kind(
        Experience, ExperienceIn, "Experience", experience.to_out, _write_experience,
        _flush_experience, drafting={"published": False}, publishing={"published": True},
    ),
    "skill": Kind(Skill, SkillIn, "Skill", skills.to_out, _write_skill, _flush_skill),
    "credential": Kind(
        Credential, CredentialIn, "Credential", credentials.to_out, _write_credential,
        _flush_credential, drafting={"published": False}, publishing={"published": True},
    ),
}


async def _row(db: AsyncSession, name: str, item_id: int) -> tuple[Kind, Any]:
    kind = KINDS[name]
    row = await db.get(kind.model, item_id)
    if row is None:
        raise not_found(kind.noun)
    return kind, row


def _editable(kind: Kind, row: Any) -> dict[str, Any]:
    """The live row as its editor would send it back."""
    fields = {info.alias or name for name, info in kind.schema.model_fields.items()}
    return {key: value for key, value in dump(kind.out(row)).items() if key in fields}


def _content(kind: Kind, data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key not in kind.drafting}


def _validated(kind: Kind, data: dict[str, Any], forced: dict[str, Any]) -> CamelModel:
    """Raises pydantic.ValidationError."""
    return kind.schema.model_validate({**_content(kind, data), **forced})


def _is_public(row: Any) -> bool:
    # Skills have no published switch; what they show is controlled by their fields.
    return bool(getattr(row, "published", True))


async def _has_history(db: AsyncSession, name: str, item_id: int) -> bool:
    found = await db.scalar(
        select(ContentRevision.id)
        .where(ContentRevision.kind == name, ContentRevision.item_id == item_id)
        .limit(1)
    )
    return found is not None


async def _remember(
    db: AsyncSession, name: str, item_id: int, data: dict[str, Any], actor: str
) -> None:
    db.add(ContentRevision(kind=name, item_id=item_id, data=data, actor=actor))
    await db.flush()


async def _prune(db: AsyncSession, name: str, item_id: int) -> list[dict[str, Any]]:
    """Drops versions beyond the limit and returns what they held. The caller commits."""
    rows = list(
        await db.scalars(
            select(ContentRevision)
            .where(ContentRevision.kind == name, ContentRevision.item_id == item_id)
            .order_by(ContentRevision.id.desc())
            .offset(MAX_REVISIONS)
        )
    )
    if rows:
        await db.execute(
            delete(ContentRevision).where(ContentRevision.id.in_([r.id for r in rows]))
        )
    return [r.data for r in rows]


async def _release(
    db: AsyncSession, name: str, item_id: int, dropped: list[dict[str, Any]]
) -> None:
    """Protected documents are destroyed once nothing can bring them back."""
    if name == "experience":
        candidates = [value for data in dropped for value in data.get("documents") or []]
        await experience.release_documents(db, item_id, candidates)


async def state(db: AsyncSession, name: str, item_id: int) -> ContentState:
    kind, row = await _row(db, name, item_id)
    draft = await db.get(ContentDraft, (name, item_id))
    live = _editable(kind, row)
    return ContentState(
        kind=name,
        id=item_id,
        published=getattr(row, "published", None),
        updated_at=row.updated_at,
        live=live,
        draft={**live, **draft.data} if draft else None,
        draft_updated_at=draft.updated_at if draft else None,
        draft_actor=draft.actor if draft else "",
    )


async def pending(db: AsyncSession) -> list[ContentDraftSummary]:
    rows = await db.scalars(select(ContentDraft).order_by(ContentDraft.updated_at.desc()))
    return [
        ContentDraftSummary(kind=r.kind, id=r.item_id, updated_at=r.updated_at) for r in rows
    ]


async def save_draft(
    db: AsyncSession, name: str, item_id: int, data: dict[str, Any], actor: str
) -> ContentState:
    """Validates and stores a draft. The public site is not touched."""
    kind, _ = await _row(db, name, item_id)
    clean = _content(kind, dump(_validated(kind, data, kind.drafting)))
    draft = await db.get(ContentDraft, (name, item_id))
    previous: dict[str, Any] = {}
    if draft is None:
        db.add(ContentDraft(kind=name, item_id=item_id, data=clean, actor=actor))
    else:
        previous = draft.data
        draft.data = clean
        draft.actor = actor
        draft.updated_at = utcnow()
    await db.commit()
    await _release(db, name, item_id, [previous])
    return await state(db, name, item_id)


async def discard(db: AsyncSession, name: str, item_id: int) -> ContentState:
    await _row(db, name, item_id)
    draft = await db.get(ContentDraft, (name, item_id))
    if draft is not None:
        data = draft.data
        await db.delete(draft)
        await db.commit()
        await _release(db, name, item_id, [data])
    return await state(db, name, item_id)


async def publish(db: AsyncSession, name: str, item_id: int, actor: str) -> ContentState:
    """Puts the draft live. Without a draft, a hidden item goes live as saved.

    Raises:
        HTTPException: 404 for an unknown item, 409 when nothing is waiting.
        pydantic.ValidationError: when the content is not fit to publish.
    """
    kind, row = await _row(db, name, item_id)
    draft = await db.get(ContentDraft, (name, item_id))
    if draft is None and _is_public(row):
        raise conflict("There is nothing new to publish.")
    live = _editable(kind, row)
    model = _validated(kind, {**live, **draft.data} if draft else live, kind.publishing)
    if _is_public(row) and not await _has_history(db, name, item_id):
        await _remember(db, name, item_id, _content(kind, live), BASELINE_ACTOR)
    old_slug = getattr(row, "slug", "")
    await kind.write(db, row, model)
    row.updated_at = utcnow()
    if draft is not None:
        await db.delete(draft)
    await db.flush()
    await _remember(db, name, item_id, _content(kind, _editable(kind, row)), actor)
    dropped = await _prune(db, name, item_id)
    await db.commit()
    await kind.flush(old_slug, row)
    await _release(db, name, item_id, dropped)
    return await state(db, name, item_id)


async def unpublish(db: AsyncSession, name: str, item_id: int) -> ContentState:
    """Takes an item off the site. Its draft and history are kept."""
    kind, row = await _row(db, name, item_id)
    if not hasattr(row, "published"):
        raise conflict("Skills are hidden with their visibility switches.")
    row.published = False
    await db.commit()
    await kind.flush(getattr(row, "slug", ""), row)
    return await state(db, name, item_id)


async def save_live[Result](
    db: AsyncSession,
    name: str,
    item_id: int,
    update: Callable[[], Awaitable[Result]],
    actor: str,
) -> Result:
    """Wraps an immediate save (the original PUT routes, still used by the current
    production admin and by list switches) so it also keeps history, and carries
    the fields it changed into a waiting draft so publishing cannot revert them."""
    kind, row = await _row(db, name, item_id)
    before = _editable(kind, row)
    was_public = _is_public(row)
    if was_public and not await _has_history(db, name, item_id):
        await _remember(db, name, item_id, _content(kind, before), BASELINE_ACTOR)
    result = await update()
    _, row = await _row(db, name, item_id)
    after = _editable(kind, row)
    changed = {k: v for k, v in _content(kind, after).items() if before.get(k) != v}
    draft = await db.get(ContentDraft, (name, item_id))
    if draft is not None and changed:
        draft.data = {**draft.data, **changed}
        draft.updated_at = utcnow()
    if _is_public(row) and (changed or not was_public):
        await _remember(db, name, item_id, _content(kind, after), actor)
    dropped = await _prune(db, name, item_id)
    await db.commit()
    await _release(db, name, item_id, dropped)
    return result


async def created(db: AsyncSession, name: str, item_id: int, actor: str) -> None:
    """Records the first version of an item that was created already public."""
    kind, row = await _row(db, name, item_id)
    if _is_public(row):
        await _remember(db, name, item_id, _content(kind, _editable(kind, row)), actor)
        await db.commit()


async def revisions(db: AsyncSession, name: str, item_id: int) -> list[RevisionOut]:
    await _row(db, name, item_id)
    rows = await db.scalars(
        select(ContentRevision)
        .where(ContentRevision.kind == name, ContentRevision.item_id == item_id)
        .order_by(ContentRevision.id.desc())
    )
    return [
        RevisionOut(id=r.id, created_at=r.created_at, actor=r.actor, data=r.data) for r in rows
    ]


async def restore(
    db: AsyncSession, name: str, item_id: int, revision_id: int, actor: str
) -> ContentState:
    """Copies an old version into the draft, so it is reviewed before going live."""
    kind, row = await _row(db, name, item_id)
    revision = await db.get(ContentRevision, revision_id)
    if revision is None or revision.kind != name or revision.item_id != item_id:
        raise not_found("Version")
    return await save_draft(db, name, item_id, {**_editable(kind, row), **revision.data}, actor)


async def _drafts(db: AsyncSession, name: str) -> dict[int, dict[str, Any]]:
    rows = await db.scalars(select(ContentDraft).where(ContentDraft.kind == name))
    return {r.item_id: r.data for r in rows}


def _preview_data(name: str, row: Any, draft: dict[str, Any]) -> Any:
    kind = KINDS[name]
    return _validated(kind, {**_editable(kind, row), **draft}, kind.drafting)


async def preview_projects(db: AsyncSession) -> list[dict[str, Any]]:
    """Every project that can be rendered, drafts applied, archived ones left out."""
    drafts = await _drafts(db, "project")
    rows = await db.scalars(
        select(Project).where(Project.archived.is_(False)).order_by(Project.sort_order, Project.id)
    )
    shown = [
        projects.shadow(r, _preview_data("project", r, drafts[r.id])) if r.id in drafts else r
        for r in rows
    ]
    return [p for p in (projects.to_public(r) for r in shown) if p is not None]


async def preview_posts(db: AsyncSession) -> list[dict[str, Any]]:
    """Every article that can be rendered, drafts applied. Never cached."""
    drafts = await _drafts(db, "post")
    shown = [
        posts.shadow(r, _preview_data("post", r, drafts[r.id])) if r.id in drafts else r
        for r in await db.scalars(select(Post))
    ]
    shown.sort(key=lambda r: (r.date, r.id), reverse=True)
    return [p for p in (posts.to_public(r) for r in shown) if p is not None]


async def preview_experience(db: AsyncSession) -> list[dict[str, Any]]:
    drafts = await _drafts(db, "experience")
    shown: list[Experience] = []
    for row in await db.scalars(select(Experience)):
        if row.id in drafts:
            copy = Experience(id=row.id)
            experience.write(copy, _preview_data("experience", row, drafts[row.id]))
            shown.append(copy)
        else:
            shown.append(row)
    return experience.to_public_list(shown)


async def preview_skills(db: AsyncSession) -> list[dict[str, Any]]:
    drafts = await _drafts(db, "skill")
    shown: list[Skill] = []
    for row in await db.scalars(select(Skill).order_by(Skill.sort_order, Skill.id)):
        if row.id in drafts:
            copy = Skill(id=row.id)
            skills.write(copy, _preview_data("skill", row, drafts[row.id]))
            shown.append(copy)
        else:
            shown.append(row)
    return skills.to_public_list(shown)


async def preview_credentials(db: AsyncSession) -> list[dict[str, Any]]:
    """Every credential with its draft applied, hidden ones included (as for
    companies), so a new one can be previewed before it is published."""
    drafts = await _drafts(db, "credential")
    shown: list[Credential] = []
    for row in await db.scalars(select(Credential)):
        if row.id in drafts:
            copy = Credential(id=row.id)
            credentials.write(copy, _preview_data("credential", row, drafts[row.id]))
            shown.append(copy)
        else:
            shown.append(row)
    return credentials.to_public_list(shown)
