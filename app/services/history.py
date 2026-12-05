"""
@file history.py
@description Low-level access to stored drafts and revisions, shared by the
content services and the versioning workflow. Imports no content service.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ContentDraft, ContentRevision


async def snapshots(db: AsyncSession, kind: str, item_id: int) -> list[dict[str, Any]]:
    """The draft and every kept revision of one item."""
    found = [
        row.data
        for row in await db.scalars(
            select(ContentRevision).where(
                ContentRevision.kind == kind, ContentRevision.item_id == item_id
            )
        )
    ]
    draft = await db.get(ContentDraft, (kind, item_id))
    if draft is not None:
        found.append(draft.data)
    return found


async def purge(db: AsyncSession, kind: str, item_id: int) -> None:
    """Forgets an item's draft and history when the item is deleted. The caller commits.

    Row ids can be reused, so nothing may outlive its item.
    """
    await db.execute(
        delete(ContentDraft).where(ContentDraft.kind == kind, ContentDraft.item_id == item_id)
    )
    await db.execute(
        delete(ContentRevision).where(
            ContentRevision.kind == kind, ContentRevision.item_id == item_id
        )
    )
