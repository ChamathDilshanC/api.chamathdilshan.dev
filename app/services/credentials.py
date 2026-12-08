"""
@file credentials.py
@description Certificates and digital badges: admin CRUD and the public list
for /credentials.

Order is never stored: newest issue first, then the most recently added, so
a new credential lands in place without a reorder step. Expiry is shown, never
enforced: an expired credential stays listed (and is marked as expired by the
site) until the owner hides it.

@author ChamathDilshanC
@created 2026-12-08
@lastModified 2026-12-08
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import flush_content, get_or_set, key
from app.models import Credential
from app.schemas.entities import (
    CredentialIn,
    CredentialIncludePublic,
    CredentialOut,
    CredentialPublic,
)
from app.services import history
from app.services.common import dump, not_found


def _skills(values: list[str]) -> list[str]:
    """Drops blanks and repeats (ignoring case), keeping the first spelling and the order."""
    seen: set[str] = set()
    kept: list[str] = []
    for value in values:
        name = " ".join(value.split())
        if name and name.lower() not in seen:
            seen.add(name.lower())
            kept.append(name)
    return kept


def _order(rows: list[Credential]) -> list[Credential]:
    return sorted(rows, key=lambda r: (r.issued_on, r.id), reverse=True)


def to_out(row: Credential) -> CredentialOut:
    return CredentialOut.model_validate(
        {
            "id": row.id,
            "kind": row.kind,
            "title": row.title,
            "issuer": row.issuer,
            "issuerLogo": row.issuer_logo,
            "image": row.image,
            "issuedOn": row.issued_on,
            "expiresOn": row.expires_on,
            "credentialId": row.credential_id,
            "credentialUrl": row.credential_url,
            "skills": row.skills or [],
            "description": row.description,
            "includes": row.includes or [],
            "published": row.published,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        }
    )


def write(row: Credential, data: CredentialIn) -> None:
    """Copies validated input onto a row. The caller commits."""
    row.kind = data.kind
    row.title = data.title
    row.issuer = data.issuer
    row.issuer_logo = data.issuer_logo
    row.image = data.image
    row.issued_on = data.issued_on
    row.expires_on = data.expires_on
    row.credential_id = data.credential_id
    row.credential_url = data.credential_url
    row.skills = _skills(data.skills)
    row.description = data.description
    row.includes = [item.model_dump(mode="json") for item in data.includes]
    row.published = data.published


async def flush() -> None:
    # Credentials show on /credentials, and llms.txt lists them for AI crawlers.
    await flush_content(tags=["credentials"], paths=["/credentials", "/llms.txt"])


async def list_admin(db: AsyncSession) -> list[CredentialOut]:
    rows = list(await db.scalars(select(Credential)))
    return [to_out(r) for r in _order(rows)]


async def get(db: AsyncSession, credential_id: int) -> Credential:
    row = await db.get(Credential, credential_id)
    if row is None:
        raise not_found("Credential")
    return row


async def create(db: AsyncSession, data: CredentialIn) -> CredentialOut:
    row = Credential()
    write(row, data)
    db.add(row)
    await db.commit()
    await flush()
    return to_out(row)


async def update(db: AsyncSession, credential_id: int, data: CredentialIn) -> CredentialOut:
    row = await get(db, credential_id)
    write(row, data)
    await db.commit()
    await flush()
    return to_out(row)


async def delete(db: AsyncSession, credential_id: int) -> str:
    row = await get(db, credential_id)
    title = row.title
    await history.purge(db, "credential", credential_id)
    await db.delete(row)
    await db.commit()
    await flush()
    return title


def to_public_list(rows: list[Credential]) -> list[dict[str, Any]]:
    """The public list for these credentials, newest issue first."""
    return [
        dump(
            CredentialPublic(
                id=r.id,
                kind=r.kind,
                title=r.title,
                issuer=r.issuer,
                issuer_logo=r.issuer_logo,
                image=r.image,
                issued_on=r.issued_on,
                expires_on=r.expires_on,
                credential_id=r.credential_id,
                credential_url=r.credential_url,
                skills=r.skills or [],
                description=r.description,
                includes=[CredentialIncludePublic.model_validate(i) for i in r.includes or []],
            )
        )
        for r in _order(rows)
    ]


async def public_list(db: AsyncSession) -> list[dict[str, Any]]:
    async def load() -> list[dict[str, Any]]:
        rows = list(await db.scalars(select(Credential).where(Credential.published.is_(True))))
        return to_public_list(rows)

    result: list[dict[str, Any]] = await get_or_set(
        key("credentials", "list"), 3600, ["credentials"], load
    )
    return result
