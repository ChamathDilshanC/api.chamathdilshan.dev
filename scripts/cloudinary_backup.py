"""
@file cloudinary_backup.py
@description Backs up original Cloudinary files before any cleanup, and verifies
the copy. Reads an inventory saved from GET /api/admin/media/inventory; writes the
files and a manifest.json whose entries the cleanup step requires.

Usage:
    python scripts/cloudinary_backup.py download inventory.json backup/
    python scripts/cloudinary_backup.py verify backup/

Only reads from Cloudinary; it never changes or deletes anything there.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

HOST = "https://res.cloudinary.com/"
MANIFEST = "manifest.json"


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


def download(
    assets: list[dict[str, Any]], target: Path, get: Callable[[str], bytes] = fetch
) -> list[str]:
    """Copy each asset's original into `target`.

    Returns:
        The problems met; a file with a problem is left out of the manifest.
    """
    target.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    problems: list[str] = []
    for asset in assets:
        public_id, url = asset["publicId"], asset["url"]
        if not url.startswith(HOST):
            problems.append(f"{public_id}: not a Cloudinary delivery URL")
            continue
        try:
            body = get(url)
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
                "url": url,
            }
        )
    (target / MANIFEST).write_text(json.dumps(entries, indent=2), encoding="utf-8")
    return problems


def verify(target: Path) -> list[str]:
    """Re-read every backed-up file and compare it with the manifest."""
    problems: list[str] = []
    for entry in json.loads((target / MANIFEST).read_text(encoding="utf-8")):
        path = target / Path(entry["file"]).name
        if not path.is_file():
            problems.append(f"{entry['publicId']}: file is missing")
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            problems.append(f"{entry['publicId']}: contents differ from the manifest")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up and verify Cloudinary originals.")
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("download")
    get.add_argument("inventory", type=Path)
    get.add_argument("target", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("target", type=Path)
    args = parser.parse_args(argv)

    if args.command == "download":
        listing = json.loads(args.inventory.read_text(encoding="utf-8"))
        problems = download(listing["assets"], args.target)
    else:
        problems = verify(args.target)
    for problem in problems:
        print(problem, file=sys.stderr)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
