"""
@file test_media_cleanup.py
@description Inventory, dry runs, the deletion guards, backups, restore drills and
system status, all against in-memory stand-ins for Cloudinary.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.integrations import cloudinary
from app.integrations.cloudinary import sign
from tests.unit.test_experience import company

ROOT = "chamathdilshan.dev"
OLD = "2020-01-01T00:00:00Z"
RUN = "/api/admin/media/cleanup/execute"


def asset(name: str, **extra: Any) -> dict[str, Any]:
    public_id = f"{ROOT}/{name}"
    return {
        "public_id": public_id,
        "format": "jpg",
        "bytes": 1000,
        "width": 1600,
        "height": 900,
        "created_at": OLD,
        "secure_url": f"https://res.cloudinary.com/demo/image/upload/v1/{public_id}.jpg",
        **extra,
    }


@pytest.fixture
def destroyed() -> list[tuple[str, str]]:
    """(public id, delivery type) of every file the fake account deleted."""
    return []


@pytest.fixture
def account(
    monkeypatch: pytest.MonkeyPatch, destroyed: list[tuple[str, str]]
) -> list[dict[str, Any]]:
    """The images the fake account holds; destroying removes them.

    Entries with "type": "authenticated" are protected documents, listed only
    when the inventory asks for that delivery type.
    """
    monkeypatch.setattr(settings, "CLOUDINARY_FOLDER", ROOT)
    images = [asset("used"), asset("orphan"), asset("new", created_at="2999-01-01T00:00:00Z")]

    async def listing(
        kind: str, prefix: str, max_pages: int = 20, *, delivery_type: str = "upload"
    ) -> Any:
        if kind != "image":
            return [], False
        found = [
            a for a in images
            if a["public_id"].startswith(prefix) and a.get("type", "upload") == delivery_type
        ]
        return found, False

    async def destroy(
        public_id: str, resource_type: str, *, delivery_type: str | None = None
    ) -> None:
        destroyed.append((public_id, delivery_type or "upload"))
        images[:] = [a for a in images if a["public_id"] != public_id]

    monkeypatch.setattr(cloudinary, "list_resources", listing)
    monkeypatch.setattr(cloudinary, "destroy", destroy)
    return images


def protected(name: str) -> dict[str, Any]:
    public_id = f"{ROOT}/experience/{name}"
    return asset(
        f"experience/{name}",
        type="authenticated",
        format="png",
        secure_url=f"https://res.cloudinary.com/demo/image/authenticated/s--x--/v1/{public_id}.png",
    )


def attach(client: TestClient, public_id: str) -> None:
    """An experience entry that shows `public_id` as a protected document."""
    registered = client.post(
        "/api/admin/experience-documents",
        json={
            "publicId": public_id,
            "version": 7,
            "signature": sign({"public_id": public_id, "version": 7}),
            "resourceType": "image",
            "deliveryType": "authenticated",
            "format": "png",
            "secureUrl": f"https://res.cloudinary.com/demo/image/authenticated/v7/{public_id}.png",
            "pages": 1,
            "bytes": 1000,
            "originalFilename": "letter.png",
        },
    )
    assert registered.status_code == 200, registered.text
    created = client.post("/api/admin/experience", json=company(documents=[registered.json()]))
    assert created.status_code == 201, created.text


def use_on_old_site(client: TestClient, url: str) -> None:
    section = client.get("/api/admin/sections/home.hero").json()
    assert client.put(
        "/api/admin/sections/home.hero", json={**section["data"], "image": url}
    ).status_code == 200


def use(client: TestClient, url: str) -> None:
    section = client.get("/api/admin/sections/v2.home.statement").json()
    data = {**section["data"], "image": {"url": url, "alt": ""}}
    assert client.put("/api/admin/sections/v2.home.statement", json=data).status_code == 200


def plan(client: TestClient, *names: str) -> Any:
    ids = [f"{ROOT}/{n}" for n in names]
    return client.post("/api/admin/media/cleanup/plan", json={"publicIds": ids}).json()


def backup(*names: str, size: int = 1000) -> list[dict[str, Any]]:
    return [{"publicId": f"{ROOT}/{n}", "bytes": size, "sha256": "a" * 64} for n in names]


def test_inventory_shows_usage_orphans_and_size(
    signed_in: TestClient, account: list[dict[str, Any]]
) -> None:
    use(signed_in, account[0]["secure_url"])
    listing = signed_in.get("/api/admin/media/inventory").json()
    by_name = {a["filename"]: a for a in listing["assets"]}
    assert listing["source"] == "cloudinary"
    assert by_name["used"]["status"] == "in-use"
    assert by_name["used"]["pages"] == ["/"]
    assert by_name["used"]["ratio"] == "16:9"
    assert by_name["orphan"]["status"] == "unused"
    assert listing["totals"]["unused"] == 2
    assert listing["totals"]["unregistered"] == 3


def test_a_plan_explains_what_is_protected(
    signed_in: TestClient, account: list[dict[str, Any]]
) -> None:
    use(signed_in, account[0]["secure_url"])
    result = plan(signed_in, "used", "orphan", "new", "ghost")
    eligible = {i["publicId"].split("/")[-1]: i["eligible"] for i in result["items"]}
    assert eligible == {"used": False, "orphan": True, "new": False, "ghost": False}
    # Deletion is off by default, so a dry run hands out no token.
    assert result["deletionEnabled"] is False
    assert result["token"] is None
    assert len(account) == 3


def test_protected_prefixes_are_never_eligible(
    signed_in: TestClient, account: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MEDIA_CLEANUP_PROTECT", f"{ROOT}/orph")
    assert plan(signed_in, "orphan")["eligible"] == 0


def test_execution_is_refused_while_disabled(
    signed_in: TestClient, account: list[dict[str, Any]]
) -> None:
    body = {"token": "x", "confirmation": "DELETE 1 ASSET", "backup": []}
    assert signed_in.post(RUN, json=body).status_code == 403


def test_deletion_needs_confirmation_and_a_matching_backup(
    signed_in: TestClient, account: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MEDIA_CLEANUP_ENABLED", True)
    result = plan(signed_in, "orphan")
    base = {"token": result["token"], "confirmation": result["confirmation"]}
    wrong = {**base, "confirmation": "yes", "backup": backup("orphan")}
    assert signed_in.post(RUN, json=wrong).status_code == 400
    assert signed_in.post(RUN, json={**base, "backup": []}).status_code == 422
    short = {**base, "backup": backup("orphan", size=1)}
    assert signed_in.post(RUN, json=short).status_code == 422
    assert len(account) == 3

    done = signed_in.post(RUN, json={**base, "backup": backup("orphan")}).json()
    assert done == {
        "results": [{"publicId": f"{ROOT}/orphan", "status": "deleted", "reason": ""}],
        "deleted": 1,
        "freedBytes": 1000,
    }
    assert [a["public_id"] for a in account] == [f"{ROOT}/used", f"{ROOT}/new"]
    logs = signed_in.get("/api/admin/audit-logs").json()
    assert logs[0]["action"] == "media.cleanup"


def test_a_file_that_came_into_use_after_planning_is_skipped(
    signed_in: TestClient, account: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MEDIA_CLEANUP_ENABLED", True)
    result = plan(signed_in, "orphan")
    use(signed_in, account[1]["secure_url"])
    done = signed_in.post(
        RUN,
        json={
            "token": result["token"],
            "confirmation": result["confirmation"],
            "backup": backup("orphan"),
        },
    ).json()
    assert done["deleted"] == 0
    assert done["results"][0]["status"] == "skipped"
    assert len(account) == 3


def test_protected_documents_are_listed_but_never_exposed(
    signed_in: TestClient, account: list[dict[str, Any]]
) -> None:
    account.extend([protected("letter"), protected("stray")])
    attach(signed_in, f"{ROOT}/experience/letter")
    listing = signed_in.get("/api/admin/media/inventory").json()
    by_name = {a["filename"]: a for a in listing["assets"]}
    letter = by_name["letter"]
    assert letter["deliveryType"] == "authenticated"
    assert letter["url"] == ""
    assert letter["status"] == "in-use"
    assert letter["pages"] == ["/about"]
    assert by_name["stray"]["status"] == "unused"
    assert listing["totals"]["protected"] == 2
    assert "authenticated/" not in json.dumps(listing)
    reasons = plan(signed_in, "experience/letter")["items"][0]["reasons"]
    assert "In use: Acme." in reasons


def test_a_protected_file_is_deleted_with_its_delivery_type(
    signed_in: TestClient,
    account: list[dict[str, Any]],
    destroyed: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MEDIA_CLEANUP_ENABLED", True)
    account.append(protected("stray"))
    result = plan(signed_in, "experience/stray")
    done = signed_in.post(
        RUN,
        json={
            "token": result["token"],
            "confirmation": result["confirmation"],
            "backup": backup("experience/stray"),
        },
    ).json()
    assert done["deleted"] == 1
    assert destroyed == [(f"{ROOT}/experience/stray", "authenticated")]
    log = signed_in.get("/api/admin/audit-logs").json()[0]
    assert (log["action"], log["target"]) == ("media.cleanup", f"{ROOT}/experience/stray")


def test_documents_recorded_on_experience_appear_without_a_listing(
    signed_in: TestClient,
) -> None:
    attach(signed_in, f"{ROOT}/experience/letter")
    listing = signed_in.get("/api/admin/media/inventory").json()
    assert listing["source"] == "database"
    letter = next(a for a in listing["assets"] if a["filename"] == "letter")
    assert letter["deliveryType"] == "authenticated"
    assert letter["status"] == "in-use"


def test_files_are_sorted_by_the_site_that_shows_them(
    signed_in: TestClient, account: list[dict[str, Any]]
) -> None:
    account.extend([asset("old-hero"), asset("portfolio-v2/home/statement")])
    use_on_old_site(signed_in, account[3]["secure_url"])
    use(signed_in, account[4]["secure_url"])
    listing = signed_in.get("/api/admin/media/inventory").json()
    by_id = {a["publicId"].removeprefix(f"{ROOT}/"): a for a in listing["assets"]}
    assert by_id["old-hero"]["site"] == "classic"
    assert by_id["old-hero"]["namespace"] == "legacy"
    assert by_id["portfolio-v2/home/statement"]["site"] == "new"
    assert by_id["portfolio-v2/home/statement"]["namespace"] == "v2"
    assert by_id["orphan"]["site"] == "none"
    totals = listing["totals"]
    assert totals["classicOnly"] == 1
    assert totals["classicOnlyBytes"] == 1000
    assert totals["legacy"] == 4
    assert totals["legacyNeeded"] == 0
    # The three unreferenced files and the old site's hero.
    assert totals["recoverableBytes"] == 4000


def test_old_site_files_stay_protected_until_the_old_site_is_retired(
    signed_in: TestClient, account: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    account.append(asset("old-hero"))
    use_on_old_site(signed_in, account[3]["secure_url"])
    item = plan(signed_in, "old-hero")["items"][0]
    assert item["eligible"] is False
    assert item["reasons"][0].startswith("In use (old site):")
    monkeypatch.setattr(settings, "MEDIA_CLASSIC_SITE_RETIRED", True)
    assert plan(signed_in, "old-hero")["items"][0]["eligible"] is True
    # Retiring the old site never frees files the new site shows.
    use(signed_in, account[3]["secure_url"])
    assert plan(signed_in, "old-hero")["items"][0]["eligible"] is False


def test_planning_is_impossible_without_a_listing(signed_in: TestClient) -> None:
    res = signed_in.post("/api/admin/media/cleanup/plan", json={"publicIds": [f"{ROOT}/a"]})
    assert res.status_code == 503


def test_cleanup_needs_a_session(client: TestClient) -> None:
    assert client.get("/api/admin/media/inventory").status_code == 401
    res = client.post("/api/admin/media/cleanup/plan", json={"publicIds": ["a"]})
    assert res.status_code == 401


def _script() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts" / "cloudinary_backup.py"
    spec = importlib.util.spec_from_file_location("cloudinary_backup", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_backup_copies_and_verifies(tmp_path: Path) -> None:
    script = _script()
    host = "https://res.cloudinary.com/demo"
    listed = [
        {"publicId": "a/b", "url": f"{host}/b.jpg", "bytes": 3, "format": "jpg"},
        {"publicId": "../../etc", "url": "https://evil.test/x", "bytes": 3},
        {"publicId": "short", "url": f"{host}/s.jpg", "bytes": 9},
    ]
    problems = script.download(listed, tmp_path, get=lambda _: b"abc")
    assert len(problems) == 2
    assert script.verify(tmp_path) == []
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest[0]["kind"] == "image"
    assert manifest[0]["deliveryType"] == "upload"
    assert json.loads((tmp_path / "metadata.json").read_text())["assets"] == listed
    copied = next(p for p in tmp_path.iterdir() if p.suffix == ".jpg")
    copied.write_bytes(b"changed")
    assert script.verify(tmp_path)


KEYS = {"cloud": "demo", "key": "k-123", "secret": "s-456", "folder": ROOT}


def test_protected_files_are_backed_up_through_expiring_signed_links(
    tmp_path: Path,
) -> None:
    script = _script()
    doc = {
        "publicId": f"{ROOT}/experience/letter",
        "url": "",
        "bytes": 3,
        "format": "png",
        "kind": "image",
        "deliveryType": "authenticated",
        "usages": [{"where": "experience:1", "label": "Acme", "state": "published"}],
    }
    assert script.download([doc], tmp_path / "a", get=lambda _: b"abc") == [
        f"{ROOT}/experience/letter: protected file; set the Cloudinary key pair"
    ]
    seen: list[str] = []

    def get(url: str) -> bytes:
        seen.append(url)
        return b"abc"

    account = script.Account(**KEYS)
    assert script.download([doc], tmp_path / "b", get=get, account=account) == []
    link = urlparse(seen[0])
    query = parse_qs(link.query)
    assert link.netloc == "api.cloudinary.com"
    assert link.path == "/v1_1/demo/image/download"
    assert query["type"] == ["authenticated"]
    assert int(query["expires_at"][0]) > 0
    assert "signature" in query
    assert "s-456" not in seen[0]
    entry = json.loads((tmp_path / "b" / "manifest.json").read_text())[0]
    assert entry["url"] == ""
    assert entry["usages"][0]["label"] == "Acme"
    assert "s-456" not in repr(account)


class FakeAccount:
    """Cloudinary's upload, download and destroy endpoints for restore drills."""

    def __init__(self, corrupt: bool = False) -> None:
        self.files: dict[str, tuple[str, bytes]] = {}
        self.calls: list[str] = []
        self.corrupt = corrupt

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if path.endswith("/download"):
            query = parse_qs(request.url.query.decode())
            kept = self.files.get(query["public_id"][0])
            if kept is None:
                return httpx.Response(404)
            return httpx.Response(200, content=kept[1] + (b"!" if self.corrupt else b""))
        body = request.content.decode("latin-1")
        public_id = body.split('name="public_id"\r\n\r\n', 1)[-1].split("\r\n", 1)[0]
        if path.endswith("/upload"):
            if public_id in self.files:
                return httpx.Response(200, json={"public_id": public_id, "existing": True})
            data = request.content.split(b"\r\n\r\n")[-1].rsplit(b"\r\n--", 1)[0]
            delivery = body.split('name="type"\r\n\r\n', 1)[-1].split("\r\n", 1)[0]
            self.files[public_id] = (delivery, data)
            return httpx.Response(200, json={"public_id": public_id, "bytes": len(data)})
        if path.endswith("/destroy"):
            form = parse_qs(body)
            self.files.pop(form["public_id"][0], None)
            return httpx.Response(200, json={"result": "ok"})
        return httpx.Response(400)


def _backup_folder(tmp_path: Path, script: Any) -> Path:
    files = {"a.jpg": b"small", "b.jpg": b"a larger file", "d.png": b"letter"}
    entries = []
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
        entries.append(
            {
                "publicId": f"{ROOT}/{Path(name).stem}",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "file": name,
                "kind": "image",
                "format": Path(name).suffix[1:],
                "deliveryType": "authenticated" if name == "d.png" else "upload",
            }
        )
    (tmp_path / "manifest.json").write_text(json.dumps(entries))
    (tmp_path / "metadata.json").write_text("{}")
    return tmp_path


def test_a_restore_drill_round_trips_copies_and_removes_only_them(tmp_path: Path) -> None:
    script = _script()
    fake = FakeAccount()
    folder = _backup_folder(tmp_path, script)
    with httpx.Client(transport=httpx.MockTransport(fake)) as client:
        problems = script.restore_check(folder, script.Account(**KEYS), client, limit=2)
    assert problems == []
    uploads = [c for c in fake.calls if c.endswith("/upload")]
    assert len(uploads) == 2
    # The smallest public file and the protected one, each deleted afterwards.
    assert fake.files == {}
    assert sum(c.endswith("/destroy") for c in fake.calls) == 2


def test_a_restore_drill_reports_a_copy_that_comes_back_different(tmp_path: Path) -> None:
    script = _script()
    fake = FakeAccount(corrupt=True)
    folder = _backup_folder(tmp_path, script)
    with httpx.Client(transport=httpx.MockTransport(fake)) as client:
        problems = script.restore_check(folder, script.Account(**KEYS), client, limit=1)
    assert problems and all("differs from the backup" in p for p in problems)
    assert fake.files == {}


def test_drill_cleanup_never_touches_files_outside_the_drill_folder() -> None:
    script = _script()
    fake = FakeAccount()
    with httpx.Client(transport=httpx.MockTransport(fake)) as client:
        with pytest.raises(RuntimeError, match="not a restore-drill copy"):
            script.destroy(client, script.Account(**KEYS), {}, f"{ROOT}/used")
    assert fake.calls == []


def test_restore_puts_back_a_missing_file_without_overwriting(tmp_path: Path) -> None:
    script = _script()
    fake = FakeAccount()
    fake.files[f"{ROOT}/b"] = ("upload", b"someone else's newer file")
    folder = _backup_folder(tmp_path, script)
    with httpx.Client(transport=httpx.MockTransport(fake)) as client:
        problems = script.restore(
            folder, script.Account(**KEYS), client, [f"{ROOT}/d", f"{ROOT}/b", f"{ROOT}/zz"]
        )
    assert problems == [
        f"{ROOT}/b: already on Cloudinary; left unchanged",
        f"{ROOT}/zz: not in this backup",
    ]
    assert fake.files[f"{ROOT}/d"] == ("authenticated", b"letter")
    assert fake.files[f"{ROOT}/b"] == ("upload", b"someone else's newer file")


def test_writing_commands_need_the_cloud_name_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _script()
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "demo")
    monkeypatch.setenv("CLOUDINARY_API_KEY", "k")
    monkeypatch.setenv("CLOUDINARY_API_SECRET", "s")
    with pytest.raises(SystemExit, match="does not match"):
        script.main(["restore-check", str(tmp_path), "--cloud", "production"])


def test_status_separates_verified_from_configured(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "secret-value")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(settings, "GITHUB_API_URL", "http://127.0.0.1:9")
    res = signed_in.get("/api/admin/system")
    checks = {c["id"]: c["status"] for c in res.json()["checks"]}
    assert checks["database"] == "ok"
    assert checks["gemini"] == "unverified"
    assert checks["groq"] == "not_configured"
    assert checks["cloudinary"] == "error"
    assert checks["github"] == "error"
    assert "secret-value" not in res.text
