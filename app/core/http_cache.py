"""HTTP cache-control policies for API responses.

Implements CACHING.md §6. Every public GET must apply one of the PUBLIC_*
policies; anything session-dependent must apply PRIVATE.
"""

import hashlib

from fastapi import Response

# public, shared-cacheable
PUBLIC_STABLE = "public, s-maxage=3600, stale-while-revalidate=86400, stale-if-error=604800"
PUBLIC_DYNAMIC = "public, s-maxage=30, stale-while-revalidate=300, stale-if-error=86400"

# never stored anywhere
PRIVATE = "private, no-store, max-age=0"

# long-lived, content-hashed assets only
IMMUTABLE = "public, max-age=31536000, immutable"

# Site content (sections, articles, skills, experience). Only the site's
# server reads it, and the site keeps its own copy that every admin save
# invalidates by tag; Redis sits behind the origin. A copy at Vercel's edge
# made that invalidation useless: the site rebuilt from the edge's old copy
# (held 5 minutes, then served stale for up to a day while refreshing), so an
# edit could stay invisible. Any cache must now revalidate with the ETag, and
# Vercel's edge keeps no copy.
PUBLIC_FRESH = "public, no-cache"

VERCEL_CDN_HEADER = "Vercel-CDN-Cache-Control"
VERCEL_CDN_NO_STORE = "no-store"


def apply_cache(response: Response, policy: str, body: bytes | None = None) -> None:
    """Attach the cache policy, Vary, and an ETag for conditional requests."""
    response.headers["Cache-Control"] = policy

    if policy == PRIVATE:
        response.headers["Vary"] = "Cookie, Authorization"
        return

    if policy == PUBLIC_FRESH:
        response.headers[VERCEL_CDN_HEADER] = VERCEL_CDN_NO_STORE
    response.headers["Vary"] = "Accept-Encoding"
    if body is not None:
        digest = hashlib.sha256(body).hexdigest()[:32]
        response.headers["ETag"] = f'W/"sha256-{digest}"'


def no_store(response: Response) -> None:
    """Shorthand for admin / auth / contact / health responses."""
    apply_cache(response, PRIVATE)
