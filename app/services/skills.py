"""Skills: admin CRUD, ordering and the public list."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import flush_content, get_or_set, key
from app.models import Skill
from app.schemas.entities import SkillIn, SkillOut, SkillPublic
from app.services import history
from app.services.common import conflict, dump, not_found


def to_out(row: Skill) -> SkillOut:
    return SkillOut.model_validate(
        {
            "id": row.id,
            "name": row.name,
            "category": row.category,
            "icon": row.icon,
            "featured": row.featured,
            "visible": row.visible,
            "sortOrder": row.sort_order,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        }
    )


def normalize_name(name: str) -> str:
    """Trims and collapses inner whitespace, so " Next.js " and "Next.js"
    are stored, and compared, as the same name."""
    return " ".join(name.split())


async def ensure_unique_name(db: AsyncSession, name: str, exclude_id: int | None = None) -> None:
    """Refuses a name another skill already has, ignoring case.

    Raises:
        HTTPException: 409 naming the skill that already uses it.
    """
    query = select(Skill.name).where(func.lower(Skill.name) == normalize_name(name).lower())
    if exclude_id is not None:
        query = query.where(Skill.id != exclude_id)
    existing = await db.scalar(query.limit(1))
    if existing is not None:
        raise conflict(f'A skill named "{existing}" already exists.')


async def _commit_unique(db: AsyncSession) -> None:
    """Commits, turning a unique-index hit (two saves racing past the check)
    into the same 409 the check gives."""
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise conflict("A skill with this name already exists.") from exc


def _apply(row: Skill, data: SkillIn) -> None:
    row.name = normalize_name(data.name)
    row.category = data.category
    row.icon = data.icon
    row.featured = data.featured
    row.visible = data.visible


async def _flush() -> None:
    # Skills appear on the home page, the case studies, every page's JSON-LD
    # (Person.knowsAbout) and /llms.txt. The "skills" tag reaches all of them;
    # the paths are rebuilt right away.
    await flush_content(tags=["skills"], paths=["/", "/llms.txt"])


def write(row: Skill, data: SkillIn) -> None:
    _apply(row, data)


async def flush() -> None:
    await _flush()


async def list_admin(db: AsyncSession) -> list[SkillOut]:
    rows = await db.scalars(select(Skill).order_by(Skill.sort_order, Skill.id))
    return [to_out(r) for r in rows]


async def get(db: AsyncSession, skill_id: int) -> Skill:
    row = await db.get(Skill, skill_id)
    if row is None:
        raise not_found("Skill")
    return row


async def create(db: AsyncSession, data: SkillIn) -> SkillOut:
    await ensure_unique_name(db, data.name)
    last = await db.scalar(select(func.max(Skill.sort_order)))
    row = Skill(sort_order=(last or 0) + 1)
    _apply(row, data)
    db.add(row)
    await _commit_unique(db)
    await _flush()
    return to_out(row)


async def update(db: AsyncSession, skill_id: int, data: SkillIn) -> SkillOut:
    row = await get(db, skill_id)
    await ensure_unique_name(db, data.name, exclude_id=skill_id)
    _apply(row, data)
    await _commit_unique(db)
    await _flush()
    return to_out(row)


async def delete(db: AsyncSession, skill_id: int) -> str:
    row = await get(db, skill_id)
    name = row.name
    await history.purge(db, "skill", skill_id)
    await db.delete(row)
    await db.commit()
    await _flush()
    return name


async def reorder(db: AsyncSession, ids: list[int]) -> list[SkillOut]:
    rows = {r.id: r for r in await db.scalars(select(Skill))}
    for position, skill_id in enumerate(ids, start=1):
        if skill_id in rows:
            rows[skill_id].sort_order = position
    await db.commit()
    await _flush()
    return await list_admin(db)


def to_public_list(rows: list[Skill]) -> list[dict[str, Any]]:
    return [
        dump(SkillPublic(name=r.name, category=r.category, icon=r.icon, featured=r.featured,
                         visible=r.visible))
        for r in rows
        if r.featured or r.visible
    ]


async def public_list(db: AsyncSession) -> list[dict[str, Any]]:
    async def load() -> list[dict[str, Any]]:
        rows = await db.scalars(select(Skill).order_by(Skill.sort_order, Skill.id))
        return to_public_list(list(rows))

    result: list[dict[str, Any]] = await get_or_set(key("skills", "list"), 3600, ["skills"], load)
    return result
