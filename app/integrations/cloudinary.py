"""Cloudinary: signed direct uploads, response verification and deletion.

Files go from the admin's browser straight to Cloudinary, so large videos never
pass through this API. This server only signs the upload, checks the signed
response before recording it, and deletes assets.
https://cloudinary.com/documentation/authentication_signatures
"""

import hashlib
import hmac
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import settings

PAGE_SIZE = 500

API_BASE = "https://api.cloudinary.com/v1_1"


class CloudinaryError(Exception):
    pass


class CloudinaryNotFound(CloudinaryError):
    pass


def _digest(payload: str) -> str:
    if settings.CLOUDINARY_SIGNATURE_ALGORITHM.lower() == "sha256":
        return hashlib.sha256(payload.encode()).hexdigest()
    # SHA-1 is Cloudinary's default request-signing algorithm, not our choice.
    return hashlib.sha1(payload.encode()).hexdigest()  # noqa: S324


_UNSIGNED = {"file", "api_key", "cloud_name", "resource_type"}


def sign(params: dict[str, Any]) -> str:
    """Cloudinary request signature: sorted key=value pairs joined by &, plus the secret."""
    pairs = sorted(
        (k, v) for k, v in params.items() if v not in (None, "") and k not in _UNSIGNED
    )
    to_sign = "&".join(f"{k}={v}" for k, v in pairs)
    return _digest(to_sign + settings.CLOUDINARY_API_SECRET)


def upload_signature(
    subfolder: str | None = None,
    *,
    delivery_type: str | None = None,
    allowed_formats: str | None = None,
) -> dict[str, Any]:
    timestamp = int(time.time())
    folder = settings.CLOUDINARY_FOLDER
    if subfolder:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", subfolder):
            raise CloudinaryError("Upload folder contains invalid path segments.")
        folder = f"{folder.rstrip('/')}/{subfolder}"
    params = {
        "timestamp": timestamp,
        "folder": folder,
        "type": delivery_type,
        "allowed_formats": allowed_formats,
    }
    result = {
        "cloud_name": settings.CLOUDINARY_CLOUD_NAME,
        "api_key": settings.CLOUDINARY_API_KEY,
        "timestamp": timestamp,
        "folder": folder,
        "signature": sign(params),
        "upload_url": f"{API_BASE}/{settings.CLOUDINARY_CLOUD_NAME}/auto/upload",
    }
    if delivery_type:
        result["delivery_type"] = delivery_type
    if allowed_formats:
        result["allowed_formats"] = allowed_formats
    return result


def verify_upload_response(public_id: str, version: int, signature: str) -> bool:
    """True when the upload response was produced by Cloudinary for this account."""
    expected = sign({"public_id": public_id, "version": version})
    return hmac.compare_digest(expected, signature)


def delivery_prefix() -> str:
    return f"https://res.cloudinary.com/{settings.CLOUDINARY_CLOUD_NAME}/"


def video_poster(url: str) -> str:
    """First-frame JPEG for a Cloudinary video URL."""
    if "/video/upload/" not in url:
        return url
    head, tail = url.split("/video/upload/", 1)
    stem = tail.rsplit(".", 1)[0] if "." in tail.rsplit("/", 1)[-1] else tail
    return f"{head}/video/upload/so_0/{stem}.jpg"


async def destroy(
    public_id: str, resource_type: str, *, delivery_type: str | None = None
) -> None:
    timestamp = int(time.time())
    params: dict[str, Any] = {
        "public_id": public_id,
        "timestamp": timestamp,
        "invalidate": "true",
    }
    if delivery_type:
        params["type"] = delivery_type
    data = {**params, "api_key": settings.CLOUDINARY_API_KEY, "signature": sign(params)}
    url = f"{API_BASE}/{settings.CLOUDINARY_CLOUD_NAME}/{resource_type}/destroy"
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            res = await client.post(url, data=data)
        except httpx.HTTPError as exc:
            raise CloudinaryError("could not reach Cloudinary") from exc
    if res.status_code != 200:
        raise CloudinaryError(f"Cloudinary responded {res.status_code}")
    result = res.json().get("result")
    if result not in {"ok", "not found"}:
        raise CloudinaryError(f"Cloudinary could not delete the asset: {result}")


async def _admin_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """A read from the Admin API, authenticated with the account key pair."""
    url = f"{API_BASE}/{settings.CLOUDINARY_CLOUD_NAME}/{path}"
    auth = (settings.CLOUDINARY_API_KEY, settings.CLOUDINARY_API_SECRET)
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            res = await client.get(url, params=params, auth=auth)
        except httpx.HTTPError as exc:
            raise CloudinaryError("could not reach Cloudinary") from exc
    if res.status_code == 404:
        raise CloudinaryNotFound("Cloudinary has no such asset")
    if res.status_code != 200:
        raise CloudinaryError(f"Cloudinary responded {res.status_code}")
    body = res.json()
    if not isinstance(body, dict):
        raise CloudinaryError("Cloudinary returned an invalid response")
    return body


async def resource(public_id: str, resource_type: str) -> dict[str, Any]:
    """What Cloudinary itself knows about one uploaded asset."""
    params = {"media_metadata": "true"} if resource_type == "video" else None
    return await _admin_get(f"resources/{resource_type}/upload/{quote(public_id)}", params)


async def list_resources(
    resource_type: str, prefix: str, max_pages: int = 20, *, delivery_type: str = "upload"
) -> tuple[list[dict[str, Any]], bool]:
    """Assets of one delivery type under `prefix`, with their tags and context.

    Protected experience documents are stored as `authenticated`, which a listing
    of `upload` assets never returns, so the inventory asks for each type.

    Returns:
        The assets, and True when the page limit cut the listing short.
    """
    found: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(max_pages):
        params: dict[str, Any] = {
            "prefix": prefix,
            "max_results": PAGE_SIZE,
            "tags": "true",
            "context": "true",
        }
        if cursor:
            params["next_cursor"] = cursor
        body = await _admin_get(f"resources/{resource_type}/{delivery_type}", params)
        found.extend(body.get("resources", []))
        cursor = body.get("next_cursor")
        if not cursor:
            return found, False
    return found, True


async def ping() -> None:
    await _admin_get("ping")


async def fetch_text(url: str, limit: int) -> str:
    """The text of one of this account's assets, refusing anything over `limit` bytes."""
    if not url.startswith(delivery_prefix()):
        raise CloudinaryError("the asset is not on this account")
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            res = await client.get(url)
        except httpx.HTTPError as exc:
            raise CloudinaryError("could not download the asset") from exc
    if res.status_code != 200 or len(res.content) > limit:
        raise CloudinaryError("the asset could not be read for inspection")
    return res.text


async def rename(public_id: str, target_public_id: str, resource_type: str) -> dict[str, Any]:
    """Move an asset to another folder while keeping its Cloudinary resource type."""
    timestamp = int(time.time())
    params: dict[str, Any] = {
        "from_public_id": public_id,
        "to_public_id": target_public_id,
        "overwrite": "false",
        "invalidate": "true",
        "timestamp": timestamp,
    }
    data = {**params, "api_key": settings.CLOUDINARY_API_KEY, "signature": sign(params)}
    url = f"{API_BASE}/{settings.CLOUDINARY_CLOUD_NAME}/{resource_type}/rename"
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            res = await client.post(url, data=data)
        except httpx.HTTPError as exc:
            raise CloudinaryError("could not reach Cloudinary") from exc
    if res.status_code != 200:
        raise CloudinaryError(f"Cloudinary rename responded {res.status_code}")
    body = res.json()
    if not isinstance(body, dict):
        raise CloudinaryError("Cloudinary returned an invalid rename response.")
    if body.get("public_id") != target_public_id or not body.get("secure_url"):
        raise CloudinaryError("Cloudinary returned an incomplete rename response.")
    return body
