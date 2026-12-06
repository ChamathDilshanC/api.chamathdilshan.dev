"""Work experience: admin CRUD and the public timeline.

Order is never stored. Roles run newest first and companies by their most
recent role (current ones on top), so the timeline stays right as roles are
added or ended.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import flush_content, get_or_set, key
from app.integrations.cloudinary import CloudinaryError, destroy
from app.models import Experience
from app.schemas.entities import (
    ExperienceDocumentIn,
    ExperienceIn,
    ExperienceOut,
    ExperiencePublic,
    ExperienceRoleIn,
)
from app.services import history
from app.services.common import dump, not_found

# Sorts after any real "YYYY-MM", so a role without an end month counts as current.
_PRESENT = "9999-12"


def _role_key(role: dict[str, Any]) -> tuple[str, str]:
    return role.get("start") or "", role.get("end") or _PRESENT


def _company_key(row: Experience) -> tuple[str, str, int]:
    roles = row.roles or []
    latest_end = max((r.get("end") or _PRESENT for r in roles), default="")
    latest_start = max((r.get("start") or "" for r in roles), default="")
    return latest_end, latest_start, row.id


def _ordered(rows: list[Experience]) -> list[Experience]:
    return sorted(rows, key=_company_key, reverse=True)


def _roles(roles: list[ExperienceRoleIn]) -> list[dict[str, Any]]:
    return sorted((dump(r) for r in roles), key=_role_key, reverse=True)


def to_out(row: Experience) -> ExperienceOut:
    return ExperienceOut.model_validate(
        {
            "id": row.id,
            "company": row.company,
            "companyUrl": row.company_url,
            "logo": row.logo,
            "location": row.location,
            "roles": row.roles,
            "documents": row.documents,
            "published": row.published,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        }
    )


def _apply(row: Experience, data: ExperienceIn) -> None:
    row.company = data.company
    row.company_url = data.company_url
    row.logo = data.logo
    row.location = data.location
    row.roles = _roles(data.roles)
    row.documents = [dump(document) for document in data.documents]
    row.published = data.published


async def _destroy_documents(documents: list[dict[str, Any]]) -> None:
    """Delete detached assets. A failed cleanup never restores a public reference."""
    for value in documents:
        try:
            document = ExperienceDocumentIn.model_validate(value)
            await destroy(
                document.public_id,
                document.resource_type,
                delivery_type="authenticated",
            )
        except (CloudinaryError, ValueError):
            # The DB reference is already gone, so the authenticated asset is no
            # longer reachable through the public API. It can be cleaned up later.
            continue


async def release_documents(
    db: AsyncSession, experience_id: int, candidates: list[dict[str, Any]]
) -> None:
    """Destroys the candidates nothing can show again: not the live company, its
    draft or any kept version."""
    if not candidates:
        return
    row = await db.get(Experience, experience_id)
    holders = await history.snapshots(db, "experience", experience_id)
    if row is not None:
        holders.append({"documents": row.documents or []})
    kept = {value.get("publicId") for held in holders for value in held.get("documents") or []}
    unused = {
        value["publicId"]: value for value in candidates if value.get("publicId") not in kept
    }
    await _destroy_documents(list(unused.values()))


async def _flush() -> None:
    # Experience shows on the home page (the old /about redirects there) and
    # in every page's JSON-LD (Person.worksFor).
    await flush_content(tags=["experience"], paths=["/"])


async def list_admin(db: AsyncSession) -> list[ExperienceOut]:
    rows = list(await db.scalars(select(Experience)))
    return [to_out(r) for r in _ordered(rows)]


async def get(db: AsyncSession, experience_id: int) -> Experience:
    row = await db.get(Experience, experience_id)
    if row is None:
        raise not_found("Experience")
    return row


def write(row: Experience, data: ExperienceIn) -> None:
    _apply(row, data)


async def flush() -> None:
    await _flush()


async def create(db: AsyncSession, data: ExperienceIn) -> ExperienceOut:
    row = Experience()
    _apply(row, data)
    db.add(row)
    await db.commit()
    await _flush()
    return to_out(row)


async def update(db: AsyncSession, experience_id: int, data: ExperienceIn) -> ExperienceOut:
    row = await get(db, experience_id)
    retained = {document.public_id for document in data.documents}
    removed = [
        value for value in (row.documents or []) if value.get("publicId") not in retained
    ]
    _apply(row, data)
    await db.commit()
    await _flush()
    await release_documents(db, experience_id, removed)
    return to_out(row)


async def delete(db: AsyncSession, experience_id: int) -> str:
    row = await get(db, experience_id)
    company = row.company
    removed = list(row.documents or [])
    for held in await history.snapshots(db, "experience", experience_id):
        removed.extend(held.get("documents") or [])
    await history.purge(db, "experience", experience_id)
    await db.delete(row)
    await db.commit()
    await _flush()
    await release_documents(db, experience_id, removed)
    return company


def to_public_list(rows: list[Experience]) -> list[dict[str, Any]]:
    """The public timeline for these companies, in display order."""
    return [
        dump(
            ExperiencePublic(
                id=r.id,
                company=r.company,
                company_url=r.company_url,
                logo=r.logo,
                location=r.location,
                roles=sorted(r.roles or [], key=_role_key, reverse=True),
                documents=[
                    {
                        "id": document["id"],
                        "label": document["label"],
                        "format": document["format"],
                        "pages": document.get("pages", 1),
                    }
                    for document in (r.documents or [])
                ],
            )
        )
        for r in _ordered(rows)
        if r.roles
    ]


async def public_list(db: AsyncSession) -> list[dict[str, Any]]:
    async def load() -> list[dict[str, Any]]:
        rows = list(await db.scalars(select(Experience).where(Experience.published.is_(True))))
        return to_public_list(rows)

    result: list[dict[str, Any]] = await get_or_set(
        key("experience", "list"), 3600, ["experience"], load
    )
    return result


async def public_document(
    db: AsyncSession, experience_id: int, document_id: str
) -> ExperienceDocumentIn | None:
    row = await db.get(Experience, experience_id)
    if row is None or not row.published:
        return None
    for value in row.documents or []:
        if value.get("id") == document_id:
            return ExperienceDocumentIn.model_validate(value)
    return None
