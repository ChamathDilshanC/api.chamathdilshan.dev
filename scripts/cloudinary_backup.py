"""
@file cloudinary_backup.py
@description Backs up original Cloudinary files and their metadata before any
cleanup, verifies the copy, and proves it can be restored. Reads an inventory
saved from GET /api/admin/media/inventory (the admin's "Export inventory" or
"Save backup list"); writes the files, a manifest.json whose entries the cleanup
step requires, and metadata.json, a copy of everything the inventory recorded.

Usage:
    python scripts/cloudinary_backup.py download inventory.json backup/
    python scripts/cloudinary_backup.py verify backup/
    python scripts/cloudinary_backup.py restore-check backup/ --cloud NAME [--limit 3]
    python scripts/cloudinary_backup.py restore backup/ --cloud NAME --public-id ID

`download` and `verify` only read. Protected (authenticated) documents need the
account key pair in the environment, for short-lived signed download links.
`restore-check` uploads copies into `<folder>/restore-drill/<time>/`, downloads
them again, compares checksums and deletes only those copies. `restore` uploads a
missing original back to its own public id and never overwrites an existing
file. Both need --cloud to repeat the cloud name, so an unintended account is
never written to; run them against a test product environment first.

Credentials come from CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY,
CLOUDINARY_API_SECRET, CLOUDINARY_SIGNATURE_ALGORITHM and CLOUDINARY_FOLDER and
are never printed.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from cloudinary.utils import private_download_url, sign_request

HOST = "https://res.cloudinary.com/"
API = "https://api.cloudinary.com/v1_1/"
MANIFEST = "manifest.json"
METADATA = "metadata.json"
DRILL = "restore-drill"
# Signed download links for protected files stop working after this long.
LINK_SECONDS = 600


@dataclass(frozen=True)
class Account:
    """The Cloudinary key pair, read from the environment and never printed."""

    cloud: str
    key: str
    secret: str
    folder: str
    algorithm: str = "sha1"

    def __repr__(self) -> str:
        return f"Account(cloud={self.cloud!r}, folder={self.folder!r})"

    @classmethod
    def from_env(cls) -> "Account | None":
        names = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")
        values = [os.environ.get(name, "").strip() for name in names]
        if not all(values):
            return None
        return cls(
            cloud=values[0],
            key=values[1],
            secret=values[2],
            folder=os.environ.get("CLOUDINARY_FOLDER", "chamathdilshan.dev").strip("/"),
            algorithm=os.environ.get("CLOUDINARY_SIGNATURE_ALGORITHM", "sha1").lower(),
        )

    def options(self, **extra: Any) -> dict[str, Any]:
        return {
            "cloud_name": self.cloud,
            "api_key": self.key,
            "api_secret": self.secret,
            "signature_algorithm": self.algorithm,
            **extra,
        }


def local_name(public_id: str, fmt: str) -> str:
    """A flat, safe file name that stays unique per public id."""
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", public_id).strip("_")[:120]
    digest = hashlib.sha256(public_id.encode()).hexdigest()[:10]
    suffix = re.sub(r"[^a-zA-Z0-9]", "", fmt)[:10]
    return f"{stem}-{digest}{'.' + suffix if suffix else ''}"


def fetch(url: str) -> bytes:
    with httpx.Client(timeout=120.0) as client:
        res = client.get(url)
    res.raise_for_status()
    return res.content


def signed_url(account: Account, public_id: str, fmt: str, kind: str, delivery: str) -> str:
    """A download link for the stored original that expires in LINK_SECONDS.

    Args:
        account: The key pair that signs the link.
        public_id: The file to read.
        fmt: Its format, as Cloudinary reports it.
        kind: image, video or raw.
        delivery: upload or authenticated.

    Returns:
        An api.cloudinary.com download URL.

    Example:
        >>> signed_url(account, "site/experience/letter", "png", "image", "authenticated")
    """
    options = account.options(
        resource_type=kind, type=delivery, expires_at=int(time.time()) + LINK_SECONDS
    )
    return str(private_download_url(public_id, fmt, **options))


def _metadata(asset: dict[str, Any]) -> dict[str, Any]:
    """What a restore needs besides the bytes."""
    keys = ("kind", "format", "deliveryType", "width", "height", "duration", "createdAt",
            "folder", "namespace", "site", "tags", "context", "usages", "pages")
    found = {k: asset[k] for k in keys if k in asset}
    found.setdefault("kind", "image")
    found.setdefault("deliveryType", "upload")
    return found


def download(
    assets: list[dict[str, Any]],
    target: Path,
    get: Callable[[str], bytes] = fetch,
    account: Account | None = None,
    listing: dict[str, Any] | None = None,
) -> list[str]:
    """Copy each asset's original and metadata into `target`.

    Args:
        assets: Inventory entries (camelCase, as the API returns them).
        target: Folder for the files, manifest.json and metadata.json.
        get: Reads a URL; replaced in tests.
        account: Needed only for protected (authenticated) files.
        listing: The whole inventory, saved as metadata.json.

    Returns:
        The problems met; a file with a problem is left out of the manifest.

    Example:
        >>> download(json.load(open("inventory.json"))["assets"], Path("backup"))
    """
    target.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    problems: list[str] = []
    for asset in assets:
        public_id, url = asset["publicId"], asset.get("url") or ""
        delivery = asset.get("deliveryType") or "upload"
        if delivery == "authenticated":
            if account is None:
                problems.append(f"{public_id}: protected file; set the Cloudinary key pair")
                continue
            kind = asset.get("kind") or "image"
            source = signed_url(account, public_id, asset.get("format", ""), kind, delivery)
        elif url.startswith(HOST):
            source = url
        else:
            problems.append(f"{public_id}: not a Cloudinary delivery URL")
            continue
        try:
            body = get(source)
        except (httpx.HTTPError, OSError) as exc:
            problems.append(f"{public_id}: download failed ({type(exc).__name__})")
            continue
        if asset.get("bytes") and len(body) != asset["bytes"]:
            problems.append(f"{public_id}: expected {asset['bytes']} bytes, got {len(body)}")
            continue
        name = local_name(public_id, asset.get("format", ""))
        (target / name).write_bytes(body)
        entries.append(
            {
                "publicId": public_id,
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
                "file": name,
                # Signed links are not kept: they carry a signature and expire.
                "url": url if delivery == "upload" else "",
                **_metadata(asset),
            }
        )
    (target / MANIFEST).write_text(json.dumps(entries, indent=2), encoding="utf-8")
    snapshot = listing if listing is not None else {"assets": assets}
    (target / METADATA).write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return problems


def verify(target: Path) -> list[str]:
    """Re-read every backed-up file and compare it with the manifest.

    Returns:
        The problems found; empty when the copy is complete.
    """
    problems: list[str] = []
    if not (target / METADATA).is_file():
        problems.append(f"{METADATA} is missing")
    for entry in _entries(target):
        path = target / Path(entry["file"]).name
        if not path.is_file():
            problems.append(f"{entry['publicId']}: file is missing")
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            problems.append(f"{entry['publicId']}: contents differ from the manifest")
    return problems


def _entries(target: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
    return entries


def _error(res: httpx.Response) -> str:
    try:
        message = str(res.json().get("error", {}).get("message", ""))[:160]
    except ValueError:
        message = ""
    return f"Cloudinary responded {res.status_code}{': ' + message if message else ''}"


def _signed(params: dict[str, Any], account: Account) -> dict[str, str]:
    return {k: str(v) for k, v in sign_request(params, account.options()).items()}


def upload(
    client: httpx.Client, account: Account, entry: dict[str, Any], data: bytes, public_id: str
) -> dict[str, Any]:
    """Upload backed-up bytes to `public_id`, keeping the kind and delivery type.

    Never overwrites: for a taken public id Cloudinary answers with the existing
    file and `existing: true`.

    Returns:
        Cloudinary's upload response.

    Raises:
        RuntimeError: when Cloudinary refuses the upload.
    """
    params: dict[str, Any] = {
        "public_id": public_id,
        "type": entry.get("deliveryType") or "upload",
        "overwrite": "false",
        "timestamp": int(time.time()),
    }
    if entry.get("tags"):
        params["tags"] = ",".join(entry["tags"])
    kind = entry.get("kind") or "image"
    res = client.post(
        f"{API}{account.cloud}/{kind}/upload",
        data=_signed(params, account),
        files={"file": (Path(entry["file"]).name, data)},
    )
    if res.status_code != 200:
        raise RuntimeError(_error(res))
    body = res.json()
    if not isinstance(body, dict) or body.get("public_id") != public_id:
        raise RuntimeError("Cloudinary returned an unexpected upload response")
    return body


def destroy(client: httpx.Client, account: Account, entry: dict[str, Any], public_id: str) -> None:
    """Delete one restore-drill copy.

    Raises:
        RuntimeError: for anything outside the drill folder, or a refusal.
    """
    if not public_id.startswith(f"{account.folder}/{DRILL}/"):
        raise RuntimeError(f"{public_id} is not a restore-drill copy; not deleting it")
    params = {
        "public_id": public_id,
        "type": entry.get("deliveryType") or "upload",
        "invalidate": "true",
        "timestamp": int(time.time()),
    }
    kind = entry.get("kind") or "image"
    res = client.post(f"{API}{account.cloud}/{kind}/destroy", data=_signed(params, account))
    if res.status_code != 200 or res.json().get("result") not in {"ok", "not found"}:
        raise RuntimeError(_error(res))


def _drill_files(entries: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """The smallest files, plus one protected file when the backup holds any."""
    ordered = sorted(entries, key=lambda e: e["bytes"])
    chosen = [e for e in ordered if e.get("deliveryType") != "authenticated"][:limit]
    protected = [e for e in ordered if e.get("deliveryType") == "authenticated"]
    if protected:
        chosen = [*chosen[: max(limit - 1, 0)], protected[0]]
    return chosen


def restore_check(
    target: Path, account: Account, client: httpx.Client, limit: int = 3
) -> list[str]:
    """Prove the backup restores: upload copies, read them back, compare, delete.

    Only copies under `<folder>/restore-drill/<time>/` are created or deleted.

    Returns:
        The problems met; empty when every copy came back byte for byte.

    Example:
        >>> restore_check(Path("backup"), Account.from_env(), httpx.Client())
    """
    problems = verify(target)
    if problems:
        return problems
    chosen = _drill_files(_entries(target), limit)
    if not chosen:
        return ["the manifest lists no files"]
    stamp = time.strftime("%Y%m%d%H%M%S")
    for entry in chosen:
        data = (target / Path(entry["file"]).name).read_bytes()
        copy_id = f"{account.folder}/{DRILL}/{stamp}/{Path(entry['file']).stem}"
        kind = entry.get("kind") or "image"
        delivery = entry.get("deliveryType") or "upload"
        try:
            upload(client, account, entry, data, copy_id)
            res = client.get(signed_url(account, copy_id, entry.get("format", ""), kind, delivery))
            if res.status_code != 200:
                problems.append(f"{entry['publicId']}: copy not readable ({res.status_code})")
            elif hashlib.sha256(res.content).hexdigest() != entry["sha256"]:
                problems.append(f"{entry['publicId']}: restored copy differs from the backup")
        except (RuntimeError, httpx.HTTPError) as exc:
            problems.append(f"{entry['publicId']}: {exc}")
        finally:
            try:
                destroy(client, account, entry, copy_id)
            except (RuntimeError, httpx.HTTPError) as exc:
                problems.append(f"{copy_id}: drill copy not removed ({exc})")
    return problems


def restore(
    target: Path, account: Account, client: httpx.Client, public_ids: list[str]
) -> list[str]:
    """Upload missing originals back to their own public ids; never overwrites.

    Returns:
        The problems met, including ids the backup does not hold.
    """
    problems = verify(target)
    if problems:
        return problems
    wanted = set(public_ids)
    for entry in _entries(target):
        if entry["publicId"] not in wanted:
            continue
        wanted.discard(entry["publicId"])
        data = (target / Path(entry["file"]).name).read_bytes()
        try:
            body = upload(client, account, entry, data, entry["publicId"])
        except (RuntimeError, httpx.HTTPError) as exc:
            problems.append(f"{entry['publicId']}: {exc}")
            continue
        if body.get("existing"):
            problems.append(f"{entry['publicId']}: already on Cloudinary; left unchanged")
        elif body.get("bytes") != entry["bytes"]:
            problems.append(f"{entry['publicId']}: Cloudinary stored {body.get('bytes')} bytes")
    problems.extend(f"{public_id}: not in this backup" for public_id in sorted(wanted))
    return problems


def _account_for_write(cloud: str) -> Account:
    account = Account.from_env()
    if account is None:
        raise SystemExit("Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET.")
    if cloud != account.cloud:
        raise SystemExit("--cloud does not match CLOUDINARY_CLOUD_NAME; nothing was changed.")
    return account


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up, verify and restore Cloudinary files.")
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("download")
    get.add_argument("inventory", type=Path)
    get.add_argument("target", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("target", type=Path)
    drill = commands.add_parser("restore-check")
    drill.add_argument("target", type=Path)
    drill.add_argument("--cloud", required=True, help="repeat the cloud name to confirm")
    drill.add_argument("--limit", type=int, default=3)
    back = commands.add_parser("restore")
    back.add_argument("target", type=Path)
    back.add_argument("--cloud", required=True, help="repeat the cloud name to confirm")
    back.add_argument("--public-id", action="append", required=True, dest="public_ids")
    args = parser.parse_args(argv)

    if args.command == "download":
        listing = json.loads(args.inventory.read_text(encoding="utf-8"))
        problems = download(
            listing["assets"], args.target, account=Account.from_env(), listing=listing
        )
    elif args.command == "verify":
        problems = verify(args.target)
    else:
        account = _account_for_write(args.cloud)
        with httpx.Client(timeout=120.0) as client:
            if args.command == "restore-check":
                problems = restore_check(args.target, account, client, max(args.limit, 1))
            else:
                problems = restore(args.target, account, client, args.public_ids)
    for problem in problems:
        print(problem, file=sys.stderr)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
