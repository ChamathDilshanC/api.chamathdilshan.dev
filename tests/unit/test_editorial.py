"""Editorial (v2) sections: defaults, drafts, publishing, revisions, preview and media rules."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.media_specs import MEDIA_SPECS, MediaFacts, check_media
from app.schemas.sections import SECTIONS
from app.services.sections import default_section

QUOTE = "/api/admin/sections/v2.home.quote"


def published(client: TestClient, key: str) -> Any:
    return client.get("/api/content").json()["sections"][key]


def test_every_editorial_section_has_valid_defaults() -> None:
    keys = [key for key in SECTIONS if key.startswith("v2.")]
    assert len(keys) == 27
    for key in keys:
        SECTIONS[key].model.model_validate(default_section(key))


def test_every_media_slot_in_a_schema_exists_in_the_registry() -> None:
    def slots(node: object) -> list[str]:
        if isinstance(node, dict):
            own = [node["mediaSpec"]] if "mediaSpec" in node else []
            return own + [s for value in node.values() for s in slots(value)]
        if isinstance(node, list):
            return [s for value in node for s in slots(value)]
        return []

    found = {s for spec in SECTIONS.values() for s in slots(spec.model.model_json_schema())}
    assert found, "editorial sections should declare media slots"
    assert found <= set(MEDIA_SPECS)


def test_a_draft_is_not_public_until_published(signed_in: TestClient) -> None:
    original = published(signed_in, "v2.home.quote")
    saved = signed_in.put(f"{QUOTE}/draft", json={**original, "attribution": "— Draft"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["hasDraft"] is True
    assert saved.json()["draft"]["attribution"] == "— Draft"
    assert published(signed_in, "v2.home.quote") == original

    done = signed_in.post(f"{QUOTE}/publish")
    assert done.status_code == 200, done.text
    assert done.json()["draft"] is None
    assert published(signed_in, "v2.home.quote")["attribution"] == "— Draft"


def test_publishing_without_a_draft_is_a_conflict(signed_in: TestClient) -> None:
    assert signed_in.post(f"{QUOTE}/publish").status_code == 409


def test_invalid_drafts_are_rejected(signed_in: TestClient) -> None:
    data = published(signed_in, "v2.home.hero")
    res = signed_in.put("/api/admin/sections/v2.home.hero/draft",
                        json={**data, "slogan": ["only one line"]})
    assert res.status_code == 422


def test_discard_removes_the_draft(signed_in: TestClient) -> None:
    data = published(signed_in, "v2.home.quote")
    signed_in.put(f"{QUOTE}/draft", json={**data, "attribution": "x"})
    res = signed_in.delete(f"{QUOTE}/draft")
    assert res.json()["hasDraft"] is False


def test_history_keeps_the_defaults_and_restores_into_a_draft(signed_in: TestClient) -> None:
    original = published(signed_in, "v2.home.quote")
    signed_in.put(QUOTE, json={**original, "attribution": "— Changed"})
    history = signed_in.get(f"{QUOTE}/revisions").json()
    assert [r["data"]["attribution"] for r in history] == ["— Changed", original["attribution"]]

    restored = signed_in.post(f"{QUOTE}/revisions/{history[-1]['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["draft"]["attribution"] == original["attribution"]
    assert published(signed_in, "v2.home.quote")["attribution"] == "— Changed"


def test_a_revision_cannot_be_restored_onto_another_section(signed_in: TestClient) -> None:
    data = published(signed_in, "v2.home.quote")
    signed_in.put(QUOTE, json=data)
    revision = signed_in.get(f"{QUOTE}/revisions").json()[0]["id"]
    res = signed_in.post(f"/api/admin/sections/v2.home.archive/revisions/{revision}/restore")
    assert res.status_code == 404


def test_preview_needs_a_live_owner_session(signed_in: TestClient) -> None:
    data = published(signed_in, "v2.home.quote")
    signed_in.put(f"{QUOTE}/draft", json={**data, "attribution": "— Preview"})
    assert signed_in.get("/api/preview/content").status_code == 401
    assert signed_in.get("/api/preview/content",
                         headers={"X-Preview-Token": "forged"}).status_code == 401

    token = signed_in.post("/api/admin/preview-token").json()["token"]
    shown = signed_in.get("/api/preview/content", headers={"X-Preview-Token": token})
    assert shown.status_code == 200
    assert shown.headers["cache-control"] == "private, no-store, max-age=0"
    assert shown.json()["sections"]["v2.home.quote"]["attribution"] == "— Preview"

    signed_in.post("/api/auth/logout")
    after = signed_in.get("/api/preview/content", headers={"X-Preview-Token": token})
    assert after.status_code == 401


def test_draft_routes_require_a_session(client: TestClient) -> None:
    assert client.put(f"{QUOTE}/draft", json={}).status_code == 401
    assert client.post(f"{QUOTE}/publish").status_code == 401
    assert client.post("/api/admin/preview-token").status_code == 401


def test_media_rules_separate_errors_from_warnings() -> None:
    spec = MEDIA_SPECS["home.statement"]
    assert check_media(spec, MediaFacts("image", "jpg", 400_000, 1600, 1600)) .errors == []
    small = check_media(spec, MediaFacts("image", "jpg", 400_000, 300, 300))
    assert any("minimum" in e for e in small.errors)
    wide = check_media(spec, MediaFacts("image", "webp", 400_000, 2400, 1000))
    assert wide.errors == [] and any("Aspect" in w for w in wide.warnings)
    assert check_media(spec, MediaFacts("image", "gif", 10, 1600, 1600)).errors
    assert check_media(spec, MediaFacts("video", "mp4", 10, 1600, 1600)).errors
    huge = check_media(spec, MediaFacts("image", "png", 40 * 1024 * 1024, 1600, 1600))
    assert any("limit" in e for e in huge.errors)


def test_home_blocks_cannot_repeat(signed_in: TestClient) -> None:
    blocks = [{"block": "hero", "visible": True}, {"block": "hero", "visible": False}]
    res = signed_in.put("/api/admin/sections/v2.home.layout", json={"blocks": blocks})
    assert res.status_code == 422


def test_about_accepts_education_and_videos(signed_in: TestClient) -> None:
    key = "/api/admin/sections/v2.about"
    data = signed_in.get(key).json()["data"]
    data["education"] = [{"title": "BSc", "organisation": "University", "period": "2022 - 2026"}]
    data["videos"] = [{"url": "https://res.cloudinary.com/demo/video/upload/v1/a.mp4"}]
    res = signed_in.put(key, json=data)
    assert res.status_code == 200, res.text
    assert published(signed_in, "v2.about")["videos"][0]["kind"] == "video"


THUMB = {"url": "https://res.cloudinary.com/demo/image/upload/v1/a.jpg", "alt": ""}


def preview_headers(client: TestClient) -> dict[str, str]:
    return {"X-Preview-Token": client.post("/api/admin/preview-token").json()["token"]}


def test_archiving_takes_a_project_off_the_site(signed_in: TestClient) -> None:
    body = {"title": "Kept", "thumbnail": THUMB, "published": True}
    created = signed_in.post("/api/admin/projects", json=body).json()
    res = signed_in.put(f"/api/admin/projects/{created['id']}", json={**body, "archived": True})
    assert res.status_code == 200, res.text
    assert (res.json()["archived"], res.json()["published"]) == (True, False)
    assert "kept" not in [p["slug"] for p in signed_in.get("/api/projects").json()]
    drafts = signed_in.get("/api/preview/projects", headers=preview_headers(signed_in)).json()
    assert "kept" not in [p["slug"] for p in drafts]


def test_drafts_with_tags_are_visible_only_in_preview(signed_in: TestClient) -> None:
    body = {"title": "Unfinished", "date": "2026-01-02", "cover": {"kind": "image", **THUMB},
            "tags": ["api", " api ", "design"]}
    created = signed_in.post("/api/admin/posts", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["tags"] == ["api", "design"]
    assert "unfinished" not in [p["slug"] for p in signed_in.get("/api/posts").json()]
    drafts = signed_in.get("/api/preview/posts", headers=preview_headers(signed_in)).json()
    assert next(p for p in drafts if p["slug"] == "unfinished")["tags"] == ["api", "design"]


def test_draft_lists_need_a_preview_pass(client: TestClient) -> None:
    for path in ("/api/preview/projects", "/api/preview/posts"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-Preview-Token": "forged"}).status_code == 401


def test_interface_text_defaults_and_rejects_blank_labels() -> None:
    model = SECTIONS["v2.interface"].model
    words = model.model_validate({}).model_dump(by_alias=True)
    assert words["footer"]["backToTop"] == "Back to top"
    assert words["notFound"]["code"] == "404"
    # A button with no words would be unusable, so a label cannot be emptied.
    with pytest.raises(ValidationError):
        model.model_validate({"footer": {"backToTop": "  "}})



def test_work_page_offers_only_fields_the_page_draws() -> None:
    fields = SECTIONS["v2.page.work"].model.model_json_schema(by_alias=True)["properties"]
    assert set(fields) == {"meta", "heading"}
    # The thoughts page prints both lines of the statement, so it cannot be left out.
    with pytest.raises(ValidationError):
        SECTIONS["v2.page.thoughts"].model.model_validate(
            {**default_section("v2.page.thoughts"), "statement": None}
        )


def test_an_image_slot_may_stay_empty_but_never_holds_an_unsafe_url() -> None:
    from app.schemas.editorial import FocalImage

    assert FocalImage.model_validate({"url": ""}).url == ""
    assert FocalImage.model_validate({"url": "   "}).url == ""  # whitespace is stripped
    assert FocalImage.model_validate({"url": "https://res.cloudinary.com/demo/a.jpg"}).url
    for bad in ("javascript:alert(1)", "data:image/png;base64,AA", "//evil.example/a.jpg"):
        with pytest.raises(ValidationError):
            FocalImage.model_validate({"url": bad})


def test_default_media_lives_only_in_the_defaults_folder() -> None:
    import re

    from app.services.sections import EDITORIAL_SEED_FILE

    seed = EDITORIAL_SEED_FILE.read_text(encoding="utf-8")
    urls = re.findall(r"https://res\.cloudinary\.com/[^\"]+", seed)
    assert urls, "the defaults should ship starter media"
    assert all("/upload/chamathdilshan.dev/defaults/" in url for url in urls), urls


def test_slot_videos_are_optional_and_validated() -> None:
    from app.schemas.editorial import Principles, Settle

    slots = ((Principles, "v2.home.principles", "panelVideo"), (Settle, "v2.home.settle", "video"))
    for model, key, field in slots:
        data = default_section(key)
        assert data[field]["kind"] == "video"
        model.model_validate({**data, field: None})
        with pytest.raises(ValidationError):
            model.model_validate({**data, field: {"kind": "video", "url": "javascript:alert(1)"}})


def test_project_blocks_ship_placeholders_that_can_be_cleared() -> None:
    from app.schemas.editorial import Gallery, SelectedWork, Spotlight

    blocks = (
        (Gallery, "v2.home.gallery", 6),
        (SelectedWork, "v2.home.selected-work", 5),
        (Spotlight, "v2.home.spotlight", 2),
    )
    for model, key, count in blocks:
        data = default_section(key)
        assert len(data["placeholders"]) == count
        model.model_validate({**data, "placeholders": []})
        too_many = data["placeholders"] + data["placeholders"][:1] * (count + 1)
        with pytest.raises(ValidationError):
            model.model_validate({**data, "placeholders": too_many})
    spotlight = default_section("v2.home.spotlight")["placeholders"]
    assert spotlight[1]["kind"] == "video" and spotlight[1]["poster"]


def test_selected_work_right_image_is_one_optional_owner_slot() -> None:
    from app.schemas.editorial import SelectedWork

    data = default_section("v2.home.selected-work")
    # Content saved before the field existed still loads, with an empty slot.
    old = {k: v for k, v in data.items() if k != "coverImage"}
    loaded = SelectedWork.model_validate(old)
    assert loaded.cover_image.url == ""
    image = "https://res.cloudinary.com/demo/image/upload/v1/chamathdilshan.dev/cover.jpg"
    chosen = SelectedWork.model_validate({**data, "coverImage": {"url": image, "alt": "Desk"}})
    assert chosen.cover_image.url == image
    with pytest.raises(ValidationError):
        SelectedWork.model_validate({**data, "coverImage": {"url": "javascript:alert(1)"}})
    # Content saved with the former separate bottom image still loads; the
    # bottom image is dropped, the top one kept.
    bottom = {"url": image.replace("cover", "detail"), "alt": "Hand"}
    legacy = SelectedWork.model_validate(
        {**data, "coverImage": {"url": image, "alt": "Desk"}, "detailImage": bottom}
    )
    assert legacy.cover_image.url == image
    assert "detailImage" not in legacy.model_dump(by_alias=True)
    props = SelectedWork.model_json_schema(by_alias=True)["properties"]
    assert "detailImage" not in props
    assert "home.selected-cover" in MEDIA_SPECS and "home.selected-detail" not in MEDIA_SPECS
    assert "home.selected-cover" in str(props["coverImage"])
    # Any size is accepted; a small file is only advised against.
    facts = MediaFacts("image", "jpg", 9_000, 300, 200)
    small = check_media(MEDIA_SPECS["home.selected-cover"], facts)
    assert small.errors == [] and small.warnings
