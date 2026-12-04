"""A small sliding-window rate limiter for the auth and contact endpoints.

Per process and in memory: enough to blunt scripted guessing on a single-owner
site. The one-time-code attempt cap is enforced in the database regardless.
"""

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.core.config import settings

_hits: dict[str, deque[float]] = defaultdict(deque)
enabled = True


def check(
    bucket: str,
    key: str,
    limit: int,
    window: float = 60.0,
    detail: str = "Too many attempts. Wait a minute and try again.",
) -> None:
    if not enabled:
        return
    now = time.monotonic()
    hits = _hits[f"{bucket}:{key}"]
    while hits and hits[0] <= now - window:
        hits.popleft()
    if len(hits) >= limit:
        retry = int(window - (now - hits[0])) + 1
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry)},
        )
    hits.append(now)


def visitor_ip(request: Request) -> str:
    """The visitor's address. Vercel sets this header at its edge; elsewhere use the socket."""
    forwarded = request.headers.get("x-vercel-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def auth_limit(request: Request) -> None:
    """FastAPI dependency for the sign-in endpoints."""
    ip = request.client.host if request.client else "unknown"
    check("auth", ip, settings.RATE_LIMIT_AUTH_PER_MINUTE)


def contact_limit(request: Request) -> None:
    """FastAPI dependency for the public contact form: a few messages per visitor per hour,
    and a ceiling across all visitors so rotating addresses cannot drain the email quota."""
    check(
        "contact",
        visitor_ip(request),
        settings.RATE_LIMIT_CONTACT_PER_HOUR,
        window=3600.0,
        detail="You have sent a few messages already. Try again in an hour.",
    )
    check(
        "contact-all",
        "*",
        settings.RATE_LIMIT_CONTACT_TOTAL_PER_HOUR,
        window=3600.0,
        detail="The form is busy right now. Please try again later or email me directly.",
    )


def document_limit(request: Request) -> None:
    """Protected documents are streamed through this API, so views are bounded."""
    check(
        "document",
        visitor_ip(request),
        settings.RATE_LIMIT_DOCUMENTS_PER_MINUTE,
        detail="Too many document views. Wait a minute and try again.",
    )


def chat_limit(request: Request) -> None:
    """Keep the public AI endpoint bounded per visitor."""
    check(
        "chat",
        visitor_ip(request),
        settings.RATE_LIMIT_CHAT_PER_HOUR,
        window=3600.0,
        detail="You have asked a lot of questions already. Try again in an hour.",
    )


def reset() -> None:
    _hits.clear()
