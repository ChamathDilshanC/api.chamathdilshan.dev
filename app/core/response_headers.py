"""
@file response_headers.py
@description ASGI middleware for headers that must hold on every response,
error responses included: admin and auth answers are never cacheable, and
public reads report how the Redis cache answered them (X-Cache).

@author ChamathDilshanC
@created 2026-12-06
@lastModified 2026-12-06
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import cache
from app.core.http_cache import PRIVATE

# Session-bound areas. A route's own no_store() covers its successful answers,
# but an HTTPException (a 401 on /api/auth/me, say) skips it and would leave
# Vercel's default "public, max-age=0, must-revalidate".
PRIVATE_PREFIXES = ("/api/admin", "/api/auth")


def is_private_path(path: str) -> bool:
    """Whether a request path belongs to the admin or auth area.

    @param path: The request path, without the query string.
    @returns: True for /api/admin and /api/auth and everything below them.
    @example: is_private_path("/api/auth/me") -> True
    """
    return any(path == p or path.startswith(p + "/") for p in PRIVATE_PREFIXES)


class ResponseHeaders:
    """Pure ASGI, so the route runs in this middleware's context and the
    cache status it records is visible here (BaseHTTPMiddleware would run it
    in a separate task)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        private = is_private_path(scope["path"])
        token = cache.cache_status.set(None)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if private:
                    headers["Cache-Control"] = PRIVATE
                    headers["Vary"] = "Cookie, Authorization"
                    if "etag" in headers:
                        del headers["etag"]
                elif scope["method"] in ("GET", "HEAD"):
                    status = cache.cache_status.get()
                    if status is not None:
                        headers["X-Cache"] = status
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            cache.cache_status.reset(token)
