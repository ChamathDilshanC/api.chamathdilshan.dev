"""
@file test_media_cleanup.py
@description Inventory, dry runs, the deletion guards, backups and system status,
all against an in-memory stand-in for Cloudinary.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.integrations import cloudinary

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
def account(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The images the fake account holds; destroying removes them."""
    monkeypatch.setattr(settings, "CLOUDINARY_FOLDER", ROOT)
    images = [asset("used"), asset("orphan"), asset("new", created_at="2999-01-01T00:00:00Z")]

    async def listing(kind: str, prefix: str, max_pages: int = 20) -> Any:
        if kind != "image":
            return [], False
        return [a for a in images if a["public_id"].startswith(prefix)], False

    async def destroy(public_id: str, resource_type: str, **_: Any) -> None:
        images[:] = [a for a in images if a["public_id"] != public_id]

    monkeypatch.setattr(cloudinary, "list_resources", listing)
    monkeypatch.setattr(cloudinary, "destroy", destroy)
    return images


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
    copied = next(p for p in tmp_path.iterdir() if p.suffix == ".jpg")
    copied.write_bytes(b"changed")
    assert script.verify(tmp_path)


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
