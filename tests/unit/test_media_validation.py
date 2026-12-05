"""
@file test_media_validation.py
@description Server-side upload checks, SVG safety and reference protection.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.integrations import cloudinary
from app.media_specs import MEDIA_SPECS
from app.security.svg import svg_problems
from app.services.media import Reference, matching

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M0 0h10"/></svg>'


def upload(public_id: str = "chamathdilshan.dev/shot", **extra: Any) -> dict[str, Any]:
    return {
        "publicId": public_id,
        "version": 5,
        "signature": cloudinary.sign({"public_id": public_id, "version": 5}),
        "resourceType": "image",
        "format": "jpg",
        "secureUrl": f"https://res.cloudinary.com/demo/image/upload/v5/{public_id}.jpg",
        **extra,
    }


def test_inert_svg_is_accepted() -> None:
    assert svg_problems(SVG) == []
    assert svg_problems(SVG.replace("<path", '<use href="#a"/><path')) == []


@pytest.mark.parametrize(
    "payload",
    [
        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
        '<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:alert(1)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><a href="&#106;avascript:alert(1)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.test/x.png"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>@import "x.css";</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(https://e.test/a)"/></svg>',
        '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>',
        "<html></html>",
        "not xml <",
    ],
)
def test_active_svg_is_refused(payload: str) -> None:
    assert svg_problems(payload)


def test_signature_for_a_slot_limits_folder_and_formats(signed_in: TestClient) -> None:
    sig = signed_in.post("/api/admin/media/sign", json={"spec": "brand.signature"}).json()
    assert sig["folder"].endswith("/portfolio-v2/branding")
    assert sig["allowedFormats"] == "svg,png,webp"
    assert sig["signature"] == cloudinary.sign(
        {
            "allowed_formats": sig["allowedFormats"],
            "folder": sig["folder"],
            "timestamp": sig["timestamp"],
        }
    )
    assert signed_in.post("/api/admin/media/sign", json={"spec": "nope"}).status_code == 422


def test_requirements_are_served_to_the_admin(signed_in: TestClient) -> None:
    specs = signed_in.get("/api/admin/media/specs").json()
    assert {s["key"] for s in specs} == set(MEDIA_SPECS)


def test_requirements_need_a_session(client: TestClient) -> None:
    assert client.get("/api/admin/media/specs").status_code == 401


def test_a_file_that_breaks_a_rule_is_refused_and_removed(
    signed_in: TestClient, cloudinary_fake: Any
) -> None:
    # The browser claims a large photo; Cloudinary says otherwise.
    cloudinary_fake.assets["chamathdilshan.dev/shot"] = {"width": 200, "height": 100}
    res = signed_in.post(
        "/api/admin/media", json=upload(width=4000, height=3000, spec="project.cover")
    )
    assert res.status_code == 422
    assert "below the minimum" in res.json()["detail"]["message"]
    assert cloudinary_fake.destroyed == ["chamathdilshan.dev/shot"]
    assert signed_in.get("/api/admin/media").json() == []


def test_old_or_foreign_files_are_never_removed(
    signed_in: TestClient, cloudinary_fake: Any
) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/old"] = {
        "format": "exe",
        "created_at": "2020-01-01T00:00:00Z",
    }
    cloudinary_fake.assets["other-app/new"] = {"format": "exe"}
    for public_id in ("chamathdilshan.dev/old", "other-app/new"):
        assert signed_in.post("/api/admin/media", json=upload(public_id)).status_code == 422
    assert cloudinary_fake.destroyed == []


def test_measurements_come_from_cloudinary_and_warnings_are_returned(
    signed_in: TestClient, cloudinary_fake: Any
) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/shot"] = {"width": 2000, "height": 2000}
    res = signed_in.post("/api/admin/media", json=upload(width=1, spec="project.cover"))
    assert res.status_code == 201, res.text
    assert res.json()["width"] == 2000
    assert any("ratio" in warning.lower() for warning in res.json()["warnings"])


def test_unsafe_svg_upload_is_refused(signed_in: TestClient, cloudinary_fake: Any) -> None:
    public_id = "chamathdilshan.dev/mark"
    cloudinary_fake.assets[public_id] = {"format": "svg"}
    url = cloudinary_fake.info(public_id, "image")["secure_url"]
    cloudinary_fake.sources[url] = SVG.replace("<path", "<script/><path")
    assert signed_in.post("/api/admin/media", json=upload(public_id)).status_code == 422
    cloudinary_fake.sources[url] = SVG
    assert signed_in.post("/api/admin/media", json=upload(public_id)).status_code == 201


def test_references_match_whole_ids_only() -> None:
    refs = [
        Reference("post:1", "One", "journal/1", "published",
                  '"https://res.cloudinary.com/demo/image/upload/v1/site/shot-2.jpg"'),
        Reference("post:2", "Two", "journal/2", "published",
                  '"https://res.cloudinary.com/demo/image/upload/v1/site/shot.jpg"'),
    ]
    assert [u.where for u in matching(refs, "site/shot")] == ["post:2"]


def test_a_draft_protects_its_image(signed_in: TestClient) -> None:
    media = signed_in.post("/api/admin/media", json=upload()).json()
    section = signed_in.get("/api/admin/sections/v2.home.statement").json()
    data = {**section["data"], "image": {"url": media["url"], "alt": "x"}}
    saved = signed_in.put("/api/admin/sections/v2.home.statement/draft", json=data)
    assert saved.status_code == 200, saved.text
    blocked = signed_in.delete(f"/api/admin/media/{media['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["usages"][0]["state"] == "draft"


def test_replacing_a_file_repoints_content_and_keeps_the_original(
    signed_in: TestClient, cloudinary_fake: Any
) -> None:
    old = signed_in.post("/api/admin/media", json=upload()).json()
    new = signed_in.post("/api/admin/media", json=upload("chamathdilshan.dev/shot-2")).json()
    path = "/api/admin/sections/v2.home.statement"
    data = signed_in.get(path).json()["data"]
    using = {**data, "image": {"url": old["url"], "alt": ""}}
    assert signed_in.put(path, json=using).status_code == 200

    res = signed_in.post(
        f"/api/admin/media/{old['id']}/replace", json={"replacementId": new["id"]}
    )
    assert res.status_code == 200, res.text
    assert [u["where"] for u in res.json()["replaced"]] == ["section:v2.home.statement"]
    assert signed_in.get(path).json()["data"]["image"]["url"] == new["url"]
    # Nothing destroyed, and the earlier version still points at the old file.
    assert cloudinary_fake.destroyed == []
    revisions = signed_in.get(f"{path}/revisions").json()
    assert any(r["data"]["image"] and r["data"]["image"]["url"] == old["url"] for r in revisions)


def test_replacing_needs_a_different_file_of_the_same_kind(signed_in: TestClient) -> None:
    old = signed_in.post("/api/admin/media", json=upload()).json()
    path = f"/api/admin/media/{old['id']}/replace"
    assert signed_in.post(path, json={"replacementId": old["id"]}).status_code == 422
    assert signed_in.post(path, json={"replacementId": 999}).status_code == 404


def test_the_requirements_document_matches_the_registry() -> None:
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "doc", root / "scripts" / "media_requirements_doc.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    written = (root / "docs" / "MEDIA_REQUIREMENTS.md").read_text(encoding="utf-8")
    assert written == module.render(), "run python scripts/media_requirements_doc.py"


def video(public_id: str = "chamathdilshan.dev/clip", **extra: Any) -> dict[str, Any]:
    return upload(
        public_id,
        resourceType="video",
        format="mp4",
        secureUrl=f"https://res.cloudinary.com/demo/video/upload/v5/{public_id}.mp4",
        **extra,
    )


@pytest.mark.parametrize(
    ("spec", "asset", "reason"),
    [
        ("project.thumbnail", {"format": "gif", "width": 2000, "height": 2000}, "GIF is not"),
        ("article.inline", {"width": 300, "height": 300}, "below the minimum"),
        ("seo.social", {"bytes": 6 * 1024 * 1024, "width": 1200, "height": 630}, "limit is 5 MB"),
        ("brand.logo", {"format": "jpg", "width": 880, "height": 240}, "JPG is not allowed"),
    ],
)
def test_each_broken_rule_refuses_an_image(
    signed_in: TestClient, cloudinary_fake: Any, spec: str, asset: dict[str, Any], reason: str
) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/shot"] = asset
    res = signed_in.post("/api/admin/media", json=upload(spec=spec))
    assert res.status_code == 422, res.text
    assert reason in res.json()["detail"]["message"]


def test_a_different_shape_is_accepted_with_a_cropping_warning(
    signed_in: TestClient, cloudinary_fake: Any
) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/shot"] = {"width": 2560, "height": 1440}
    res = signed_in.post("/api/admin/media", json=upload(spec="project.thumbnail"))
    assert res.status_code == 201, res.text
    assert any("cropped" in warning for warning in res.json()["warnings"])


@pytest.mark.parametrize(
    ("asset", "reason"),
    [
        ({"format": "avi", "width": 1920, "height": 1080}, "cannot be uploaded"),
        ({"format": "mov", "width": 1920, "height": 1080}, "MOV is not allowed"),
        ({"width": 640, "height": 360}, "below the minimum"),
        ({"bytes": 120 * 1024 * 1024, "width": 1920, "height": 1080}, "larger than 100 MB"),
    ],
)
def test_invalid_videos_are_refused(
    signed_in: TestClient, cloudinary_fake: Any, asset: dict[str, Any], reason: str
) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/clip"] = asset
    res = signed_in.post("/api/admin/media", json=video(spec="video.landscape"))
    assert res.status_code == 422, res.text
    assert reason in res.json()["detail"]["message"]


def test_a_long_video_is_accepted_with_a_warning(
    signed_in: TestClient, cloudinary_fake: Any
) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/clip"] = {
        "width": 1920, "height": 1080, "duration": 95.0,
    }
    res = signed_in.post("/api/admin/media", json=video(spec="video.landscape"))
    assert res.status_code == 201, res.text
    assert any("95s" in warning for warning in res.json()["warnings"])


def test_an_image_cannot_fill_a_video_slot(signed_in: TestClient, cloudinary_fake: Any) -> None:
    cloudinary_fake.assets["chamathdilshan.dev/shot"] = {"width": 1920, "height": 1080}
    res = signed_in.post("/api/admin/media", json=upload(spec="video.landscape"))
    assert res.status_code == 422
    assert "accepts video files" in res.json()["detail"]["message"]


@pytest.mark.parametrize(
    ("size", "advice"),
    [
        ((640, 800), "Recommended size"),
        ((1080, 1080), "Aspect ratio"),
        ((3000, 1200), "Aspect ratio"),
        ((900, 2400), "Aspect ratio"),
    ],
)
def test_the_hero_portrait_accepts_any_size(
    signed_in: TestClient, cloudinary_fake: Any, size: tuple[int, int], advice: str
) -> None:
    width, height = size
    cloudinary_fake.assets["chamathdilshan.dev/shot"] = {"width": width, "height": height}
    res = signed_in.post("/api/admin/media", json=upload(spec="profile.hero"))
    assert res.status_code == 201, res.text
    assert any(advice in warning for warning in res.json()["warnings"])
