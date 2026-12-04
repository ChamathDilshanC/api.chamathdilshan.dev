"""Protected work-experience document uploads and delivery.

Visitors never receive a Cloudinary address. Cloudinary's signed addresses for
authenticated files do not expire, so this API fetches the file itself and passes
on only the bytes.
"""

import secrets
from pathlib import PurePath

import cloudinary
import httpx
from cloudinary.utils import cloudinary_url

from app.core.config import settings
from app.integrations import cloudinary as cloudinary_api
from app.integrations.cloudinary import CloudinaryError
from app.schemas.entities import (
    ExperienceDocumentIn,
    ExperienceDocumentRegister,
    ExperienceDocumentSignature,
)

MAX_DOCUMENT_BYTES = 15 * 1024 * 1024
# What a visitor may be sent; the delivery transformation keeps files far below this.
_DELIVERED_TYPES = frozenset({"image/png", "image/webp", "image/jpeg", "image/avif"})


def _require_configured() -> None:
    if not settings.cloudinary_configured:
        raise CloudinaryError("Cloudinary is not configured.")


def signature(subfolder: str | None = None) -> ExperienceDocumentSignature:
    """Sign an authenticated browser upload into the experience folder."""
    _require_configured()
    suffix = "experience" if not subfolder else f"experience/{subfolder}"
    return ExperienceDocumentSignature.model_validate(
        cloudinary_api.upload_signature(suffix, delivery_type="authenticated")
    )


def register(data: ExperienceDocumentRegister) -> ExperienceDocumentIn:
    """Validate Cloudinary's signed response and return a storable reference."""
    _require_configured()
    if data.resource_type != "image" or data.format != "png":
        raise CloudinaryError("Only PNG documents are supported.")
    if not cloudinary_api.verify_upload_response(data.public_id, data.version, data.signature):
        raise CloudinaryError("Cloudinary upload signature is invalid.")

    folder = settings.CLOUDINARY_FOLDER.strip("/")
    if not data.public_id.startswith(f"{folder}/experience/"):
        raise CloudinaryError("Document was uploaded outside the experience folder.")
    expected_url = (
        f"{cloudinary_api.delivery_prefix()}{data.resource_type}/authenticated/"
    )
    if not data.secure_url.startswith(expected_url):
        raise CloudinaryError("Document URL is not an authenticated Cloudinary asset.")
    if data.bytes > MAX_DOCUMENT_BYTES:
        raise CloudinaryError("Document is larger than 15 MB.")

    filename = PurePath(data.original_filename).name[:300]
    label = PurePath(filename).stem.replace("_", " ").replace("-", " ").strip()
    return ExperienceDocumentIn(
        id=secrets.token_urlsafe(12),
        label=label[:80] or "Document",
        public_id=data.public_id,
        version=data.version,
        resource_type=data.resource_type,
        format=data.format,
        pages=data.pages,
        bytes=data.bytes,
        original_filename=filename,
    )


def delivery_url(document: ExperienceDocumentIn) -> str:
    """The signed CDN address of a protected document. Server-side use only."""
    _require_configured()
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        signature_algorithm=settings.CLOUDINARY_SIGNATURE_ALGORITHM,
        secure=True,
    )
    url, _ = cloudinary_url(
        document.public_id,
        resource_type=document.resource_type,
        type="authenticated",
        format=document.format,
        sign_url=True,
        transformation={
            "width": 1800,
            "height": 2400,
            "crop": "limit",
            "fetch_format": "auto",
            "quality": "auto",
        },
    )
    return str(url)


async def fetch(document: ExperienceDocumentIn) -> tuple[bytes, str]:
    """Downloads the delivery rendition of a protected document.

    Returns the bytes and their content type. Raises CloudinaryError when the
    file cannot be fetched or is not an image of a sensible size; the message
    never includes the signed address.
    """
    url = delivery_url(document)
    chunks: list[bytes] = []
    size = 0
    try:
        async with (
            httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client,
            client.stream("GET", url, headers={"Accept": "image/webp,image/png"}) as response,
        ):
            if response.status_code != 200:
                raise CloudinaryError(f"Document delivery returned {response.status_code}.")
            content_type = response.headers.get("content-type", "").split(";")[0].strip()
            if content_type not in _DELIVERED_TYPES:
                raise CloudinaryError("Document delivery returned an unexpected file type.")
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_DOCUMENT_BYTES:
                    raise CloudinaryError("Delivered document is larger than allowed.")
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise CloudinaryError(f"Document delivery failed: {type(exc).__name__}.") from None
    return b"".join(chunks), content_type
