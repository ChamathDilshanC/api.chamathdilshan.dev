"""
@file routes.py
@description The public event collector. It accepts only the site's own origins,
reads the body as text (so browsers can send it with sendBeacon without a
preflight), honours Do Not Track and Global Privacy Control, and always answers
204 so it reveals nothing about filtering.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import ValidationError

from app.core.config import settings
from app.core.http_cache import no_store
from app.schemas.analytics import CollectIn
from app.security import rate_limit
from app.security.deps import DB
from app.services import analytics

router = APIRouter()

MAX_BODY = 2048


@router.post("/analytics/collect", status_code=status.HTTP_204_NO_CONTENT)
async def collect(request: Request, response: Response, db: DB) -> None:
    no_store(response)
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin not in settings.cors_origins:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Request origin is not allowed.")
    if request.headers.get("sec-gpc") == "1" or request.headers.get("dnt") == "1":
        return
    # The address is used for this limit and the daily hash, and never stored.
    ip = rate_limit.visitor_ip(request)
    rate_limit.check("analytics", ip, settings.RATE_LIMIT_ANALYTICS_PER_MINUTE)

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY:
            raise HTTPException(413, detail="Event is too large.")
    try:
        event = CollectIn.model_validate_json(bytes(body))
    except ValidationError as exc:
        raise HTTPException(422, detail="Event is not valid.") from exc

    await analytics.record(
        db,
        event,
        ip=ip,
        user_agent=request.headers.get("user-agent", ""),
        country=request.headers.get("x-vercel-ip-country", "").upper(),
        origin=origin,
    )
