"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse

from app.api.admin.routes import router as admin_router
from app.api.analytics.routes import router as analytics_router
from app.api.auth.routes import router as auth_router
from app.api.chat.routes import close_provider_client
from app.api.chat.routes import router as chat_router
from app.api.contact.routes import router as contact_router
from app.api.content.routes import router as public_router
from app.core.config import settings
from app.core.db import dispose_engine
from app.core.http_cache import no_store
from app.core.response_headers import ResponseHeaders
from app.security.tokens import session_secret

logging.basicConfig(level=settings.LOG_LEVEL.upper())
log = logging.getLogger(__name__)
LOGO_PATH = Path(__file__).resolve().parent / "assets" / "Logo.png"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("starting api in %s mode", settings.APP_ENV)
    session_secret()  # fail fast in production when SESSION_SECRET is missing
    if not settings.admin_email:
        log.warning("ADMIN_EMAIL is not set — nobody can sign in to the admin panel")
    yield
    from app.core.cache import get_redis

    redis = get_redis()
    if redis is not None:
        await redis.aclose()
    await close_provider_client()
    await dispose_engine()


app = FastAPI(
    title="chamathdilshan.dev API",
    version="0.2.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(LOGO_PATH, media_type="image/png")


if not settings.is_production:

    @app.get("/docs", include_in_schema=False)
    async def swagger_ui() -> HTMLResponse:
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title=f"{app.title} - Swagger UI",
            swagger_favicon_url="/favicon.ico",
        )

# Explicit origins only — never "*" for an API that carries a session cookie.
# (SECURITY.md §19)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "If-None-Match"],
    max_age=600,
)
# Outermost of ours: no-store on admin/auth answers (errors included) and an
# X-Cache header on public reads.
app.add_middleware(ResponseHeaders)


@app.get("/")
async def root(response: Response) -> dict[str, str]:
    """A short description for anyone who opens the API's address in a browser."""
    no_store(response)
    return {
        "name": "Chamath Dilshan API",
        "description": (
            "The backend behind Chamath Dilshan's portfolio: it serves the projects, "
            "journal articles, skills and page content, and delivers contact-form messages."
        ),
        "website": settings.PUBLIC_SITE_URL,
        "health": "/api/health",
    }


@app.get("/api/health")
async def health(response: Response) -> dict[str, str]:
    no_store(response)
    return {"status": "ok"}


app.include_router(public_router, prefix="/api", tags=["public"])
app.include_router(analytics_router, prefix="/api", tags=["analytics"])
app.include_router(contact_router, prefix="/api", tags=["contact"])
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
app.include_router(chat_router, prefix="/api", tags=["chat"])
app.include_router(admin_router, prefix="/api/admin", tags=["admin"])
