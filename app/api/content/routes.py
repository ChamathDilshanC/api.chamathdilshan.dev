"""Unauthenticated, cacheable reads for the public site (CACHING.md §6)."""

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request, Response, status

from app.core.http_cache import PUBLIC_FRESH, apply_cache, no_store
from app.integrations.cloudinary import CloudinaryError
from app.security import preview
from app.security.deps import DB
from app.security.rate_limit import document_limit
from app.services import (
    credentials,
    documents,
    experience,
    posts,
    projects,
    sections,
    skills,
    versions,
)

log = logging.getLogger(__name__)
router = APIRouter()

SlugParam = Annotated[str, Path(max_length=120, pattern=r"^[a-z0-9-]+$")]
DocumentIdParam = Annotated[str, Path(max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
PreviewPass = Annotated[str | None, Header(alias="X-Preview-Token", max_length=500)]


async def _require_preview(db: DB, response: Response, token: str | None) -> None:
    """Marks the answer uncacheable and refuses anyone without a live preview pass."""
    no_store(response)
    if not await preview.verify(db, token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="The preview link has expired.")


def _cached(request: Request, response: Response, payload: Any) -> Any:
    """Public response that every cache must revalidate (never kept at Vercel's
    edge, see PUBLIC_FRESH); answers 304 when the client's ETag is current."""
    body = json.dumps(payload, separators=(",", ":"), default=str).encode()
    apply_cache(response, PUBLIC_FRESH, body)
    etag = response.headers.get("etag")
    if etag and request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=dict(response.headers))
    return payload


@router.get("/content")
async def content(request: Request, response: Response, db: DB) -> Any:
    """Every editable section of the site, keyed by section name."""
    return _cached(request, response, await sections.public_content(db))


@router.get("/preview/content")
async def preview_content(
    response: Response,
    db: DB,
    token: PreviewPass = None,
) -> Any:
    """Drafts laid over published content, for a signed-in owner's preview only."""
    await _require_preview(db, response, token)
    return await sections.preview_content(db)


@router.get("/preview/projects")
async def preview_projects(response: Response, db: DB, token: PreviewPass = None) -> Any:
    await _require_preview(db, response, token)
    return await versions.preview_projects(db)


@router.get("/preview/posts")
async def preview_posts(response: Response, db: DB, token: PreviewPass = None) -> Any:
    await _require_preview(db, response, token)
    return await versions.preview_posts(db)


@router.get("/preview/experience")
async def preview_experience(response: Response, db: DB, token: PreviewPass = None) -> Any:
    await _require_preview(db, response, token)
    return await versions.preview_experience(db)


@router.get("/preview/skills")
async def preview_skills(response: Response, db: DB, token: PreviewPass = None) -> Any:
    await _require_preview(db, response, token)
    return await versions.preview_skills(db)


@router.get("/preview/credentials")
async def preview_credentials(response: Response, db: DB, token: PreviewPass = None) -> Any:
    await _require_preview(db, response, token)
    return await versions.preview_credentials(db)


@router.get("/projects")
async def list_projects(request: Request, response: Response, db: DB) -> Any:
    payload = await projects.public_list(db)
    no_store(response)
    return payload


@router.get("/projects/{slug}")
async def get_project(slug: SlugParam, request: Request, response: Response, db: DB) -> Any:
    no_store(response)
    project = await projects.public_get(db, slug)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return project


@router.get("/posts")
async def list_posts(request: Request, response: Response, db: DB) -> Any:
    return _cached(request, response, await posts.public_list(db))


@router.get("/posts/{slug}")
async def get_post(slug: SlugParam, request: Request, response: Response, db: DB) -> Any:
    post = await posts.public_get(db, slug)
    if post is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Article not found.")
    return _cached(request, response, post)


@router.get("/skills")
async def list_skills(request: Request, response: Response, db: DB) -> Any:
    return _cached(request, response, await skills.public_list(db))


@router.get("/experience")
async def list_experience(request: Request, response: Response, db: DB) -> Any:
    """Companies with their roles, most recent first."""
    return _cached(request, response, await experience.public_list(db))


@router.get("/credentials")
async def list_credentials(request: Request, response: Response, db: DB) -> Any:
    """Published certificates and badges, newest issue first."""
    return _cached(request, response, await credentials.public_list(db))


@router.get(
    "/experience/{experience_id}/documents/{document_id}",
    dependencies=[Depends(document_limit)],
)
async def view_experience_document(
    experience_id: int, document_id: DocumentIdParam, db: DB
) -> Response:
    """The bytes of a published document, for on-screen viewing only."""
    document = await experience.public_document(db, experience_id, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found.")
    try:
        body, content_type = await documents.fetch(document)
    except CloudinaryError as exc:
        log.warning("protected document %s unavailable: %s", document_id, exc)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Document is temporarily unavailable."
        ) from exc
    return Response(
        content=body,
        media_type=content_type,
        headers={
            "Cache-Control": "private, max-age=60",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            # The public site is a different origin and shows this in an <img>.
            "Cross-Origin-Resource-Policy": "cross-origin",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "X-Robots-Tag": "noindex, noarchive",
        },
    )
