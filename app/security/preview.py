"""
@file preview.py
@description Authenticated draft preview. The owner asks for a signed, short-lived
token; the frontend server presents it to read drafts. The token is tied to the
admin session, so signing out revokes it.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import utcnow
from app.models import AdminSession
from app.schemas.common import CamelModel
from app.security.tokens import seal, unseal

SALT = "section-preview"
TTL_SECONDS = 1800


class PreviewToken(CamelModel):
    token: str
    expires_in: int = TTL_SECONDS


def issue(session: AdminSession) -> PreviewToken:
    """Sign a preview pass for a live admin session."""
    return PreviewToken(token=seal(SALT, {"session": session.id}))


async def verify(db: AsyncSession, token: str | None) -> bool:
    """True while the token is fresh and its session is still signed in as the owner."""
    value = unseal(SALT, token, TTL_SECONDS)
    if value is None or not isinstance(value.get("session"), int):
        return False
    session = await db.get(AdminSession, value["session"])
    return (
        session is not None
        and session.revoked_at is None
        and session.expires_at > utcnow()
        and bool(settings.admin_email)
        and session.email == settings.admin_email
    )
