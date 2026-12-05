"""
@file test_versions.py
@description Drafts, publishing, history and restoration for projects,
articles, experience and skills: published content never changes until the
owner publishes.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.services import experience as experience_service
from app.services import versions
from tests.unit.test_admin import THUMB, project
from tests.unit.test_experience import company

ADMIN = "/api/admin"


def article(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Notes",
        "category": "Web",
        "date": "2026-05-01",
        "excerpt": "First",
        "cover": {"kind": "image", **THUMB},
        "sections": [],
        "published": True,
    }
    body.update(overrides)
    return body


def create(client: TestClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{ADMIN}/{path}", json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


def draft(client: TestClient, kind: str, item: int, body: dict[str, Any]) -> dict[str, Any]:
    response = client.put(f"{ADMIN}/content/{kind}/{item}/draft", json=body)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def publish(client: TestClient, kind: str, item: int) -> dict[str, Any]:
    response = client.post(f"{ADMIN}/content/{kind}/{item}/publish")
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def history(client: TestClient, kind: str, item: int) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = client.get(f"{ADMIN}/content/{kind}/{item}/revisions").json()
    return result


def preview(client: TestClient, path: str) -> Any:
    token = client.post(f"{ADMIN}/preview-token").json()["token"]
    return client.get(f"/api/preview/{path}", headers={"X-Preview-Token": token}).json()


def test_drafts_need_a_session(client: TestClient) -> None:
    assert client.get(f"{ADMIN}/content/project/1").status_code == 401
    assert client.put(f"{ADMIN}/content/project/1/draft", json={}).status_code == 401
    assert client.post(f"{ADMIN}/content/project/1/publish").status_code == 401
    assert client.get("/api/preview/experience").status_code == 401
    assert client.get("/api/preview/skills").status_code == 401


def test_editing_a_published_project_leaves_the_site_alone(signed_in: TestClient) -> None:
    made = create(signed_in, "projects", project())
    saved = draft(signed_in, "project", made["id"], project(title="Rewritten", slug="renamed"))
    assert saved["published"] is True
    assert saved["draft"]["title"] == "Rewritten"
    assert saved["live"]["title"] == "Aegis Zero"
    assert saved["draftUpdatedAt"]

    public = signed_in.get("/api/projects").json()
    assert [(p["slug"], p["title"]) for p in public] == [("aegis-zero", "Aegis Zero")]
    assert preview(signed_in, "projects")[0]["title"] == "Rewritten"
    assert signed_in.get(f"{ADMIN}/projects/{made['id']}").json()["title"] == "Aegis Zero"
    assert signed_in.get(f"{ADMIN}/content-drafts").json()[0]["kind"] == "project"
    assert signed_in.get(f"{ADMIN}/overview").json()["drafts"] == 1

    done = publish(signed_in, "project", made["id"])
    assert done["draft"] is None
    assert signed_in.get("/api/projects").json()[0]["slug"] == "renamed"
    titles = [r["data"]["title"] for r in history(signed_in, "project", made["id"])]
    assert titles == ["Rewritten", "Aegis Zero"]


def test_restoring_copies_into_the_draft_until_published(signed_in: TestClient) -> None:
    made = create(signed_in, "posts", article())
    draft(signed_in, "post", made["id"], article(title="Second"))
    publish(signed_in, "post", made["id"])
    first = history(signed_in, "post", made["id"])[-1]

    restored = signed_in.post(f"{ADMIN}/content/post/{made['id']}/revisions/{first['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["draft"]["title"] == "Notes"
    assert signed_in.get("/api/posts").json()[0]["title"] == "Second"
    publish(signed_in, "post", made["id"])
    assert signed_in.get("/api/posts").json()[0]["title"] == "Notes"


def test_versions_belong_to_their_item(signed_in: TestClient) -> None:
    one = create(signed_in, "posts", article())
    two = create(signed_in, "posts", article(title="Other"))
    foreign = history(signed_in, "post", one["id"])[0]["id"]
    for kind, item in (("post", two["id"]), ("project", one["id"])):
        response = signed_in.post(f"{ADMIN}/content/{kind}/{item}/revisions/{foreign}/restore")
        assert response.status_code == 404


def test_a_new_article_stays_hidden_until_it_is_publishable(signed_in: TestClient) -> None:
    made = create(signed_in, "posts", article(published=False, cover=None))
    draft(signed_in, "post", made["id"], article(published=False, cover=None, title="Idea"))
    refused = signed_in.post(f"{ADMIN}/content/post/{made['id']}/publish")
    assert refused.status_code == 422
    assert signed_in.get("/api/posts").json() == []

    draft(signed_in, "post", made["id"], article(title="Ready"))
    assert publish(signed_in, "post", made["id"])["published"] is True
    assert signed_in.get("/api/posts").json()[0]["title"] == "Ready"
    again = signed_in.post(f"{ADMIN}/content/post/{made['id']}/publish")
    assert again.status_code == 409


def test_unpublish_keeps_the_draft_and_history(signed_in: TestClient) -> None:
    made = create(signed_in, "projects", project())
    draft(signed_in, "project", made["id"], project(title="Waiting"))
    hidden = signed_in.post(f"{ADMIN}/content/project/{made['id']}/unpublish").json()
    assert hidden["published"] is False
    assert hidden["draft"]["title"] == "Waiting"
    assert signed_in.get("/api/projects").json() == []
    assert len(history(signed_in, "project", made["id"])) == 1


def test_discard_returns_to_the_published_version(signed_in: TestClient) -> None:
    made = create(signed_in, "projects", project())
    draft(signed_in, "project", made["id"], project(title="Scrapped"))
    cleared = signed_in.delete(f"{ADMIN}/content/project/{made['id']}/draft").json()
    assert cleared["draft"] is None
    assert preview(signed_in, "projects")[0]["title"] == "Aegis Zero"


def test_immediate_saves_keep_history_and_do_not_undo_in_a_draft(signed_in: TestClient) -> None:
    made = create(signed_in, "projects", project(featured=True))
    draft(signed_in, "project", made["id"], project(title="Draft title", featured=True))
    # A list switch uses the original PUT with the live content.
    toggled = signed_in.put(f"{ADMIN}/projects/{made['id']}", json=project(featured=False))
    assert toggled.status_code == 200, toggled.text
    waiting = signed_in.get(f"{ADMIN}/content/project/{made['id']}").json()["draft"]
    assert (waiting["title"], waiting["featured"]) == ("Draft title", False)
    assert [r["data"]["featured"] for r in history(signed_in, "project", made["id"])] == [
        False, True,
    ]


def test_experience_drafts_preview_before_they_show(signed_in: TestClient) -> None:
    made = create(signed_in, "experience", company())
    draft(signed_in, "experience", made["id"], company(location="Kandy"))
    assert signed_in.get("/api/experience").json()[0]["location"] == "Colombo, Sri Lanka"
    assert preview(signed_in, "experience")[0]["location"] == "Kandy"
    publish(signed_in, "experience", made["id"])
    assert signed_in.get("/api/experience").json()[0]["location"] == "Kandy"


def test_skills_have_drafts_too(signed_in: TestClient) -> None:
    made = create(signed_in, "skills", {"name": "Go", "featured": False, "visible": False})
    assert signed_in.get("/api/skills").json() == []
    draft(signed_in, "skill", made["id"], {"name": "Golang", "visible": True})
    assert signed_in.get("/api/skills").json() == []
    assert preview(signed_in, "skills")[0]["name"] == "Golang"
    state = signed_in.post(f"{ADMIN}/content/skill/{made['id']}/publish")
    assert state.status_code == 200, state.text
    assert signed_in.get("/api/skills").json()[0]["name"] == "Golang"
    assert signed_in.post(f"{ADMIN}/content/skill/{made['id']}/unpublish").status_code == 409


def test_deleting_an_item_forgets_its_history(signed_in: TestClient) -> None:
    made = create(signed_in, "posts", article())
    draft(signed_in, "post", made["id"], article(title="Gone"))
    assert signed_in.delete(f"{ADMIN}/posts/{made['id']}").status_code == 204
    assert signed_in.get(f"{ADMIN}/content-drafts").json() == []
    reused = create(signed_in, "posts", article(title="Fresh", published=False))
    assert history(signed_in, "post", reused["id"]) == []


def test_history_is_capped(signed_in: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(versions, "MAX_REVISIONS", 3)
    made = create(signed_in, "posts", article())
    for number in range(5):
        draft(signed_in, "post", made["id"], article(title=f"Edit {number}"))
        publish(signed_in, "post", made["id"])
    assert [r["data"]["title"] for r in history(signed_in, "post", made["id"])] == [
        "Edit 4", "Edit 3", "Edit 2",
    ]


def test_protected_documents_survive_while_history_can_restore_them(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    destroyed: list[str] = []

    async def destroy(public_id: str, *_: Any, **__: Any) -> None:
        destroyed.append(public_id)

    monkeypatch.setattr(experience_service, "destroy", destroy)
    document = {
        "id": "document00000001", "label": "Letter", "publicId": "site/experience/letter",
        "version": 1, "resourceType": "image", "format": "png", "pages": 1, "bytes": 10,
        "originalFilename": "letter.png",
    }
    made = create(signed_in, "experience", company(documents=[document]))
    draft(signed_in, "experience", made["id"], company(documents=[]))
    publish(signed_in, "experience", made["id"])
    # Off the site at once, but kept so the previous version can come back.
    assert signed_in.get("/api/experience").json()[0]["documents"] == []
    path = f"/api/experience/{made['id']}/documents/{document['id']}"
    assert signed_in.get(path).status_code == 404
    assert destroyed == []

    assert signed_in.delete(f"{ADMIN}/experience/{made['id']}").status_code == 204
    assert destroyed == ["site/experience/letter"]


def test_media_used_only_by_a_draft_or_history_is_still_referenced(
    signed_in: TestClient,
) -> None:
    made = create(signed_in, "projects", project())
    other = {"url": "https://res.cloudinary.com/demo/image/upload/v1/site/draft-only.jpg",
             "alt": "D"}
    draft(signed_in, "project", made["id"], project(thumbnail=other))

    import asyncio

    from app.core.db import get_sessionmaker
    from app.services import media

    async def states() -> set[str]:
        async with get_sessionmaker()() as db:
            return {u.state for u in media.matching(await media.references(db), "site/draft-only")}

    assert asyncio.run(states()) == {"draft"}
    publish(signed_in, "project", made["id"])
    assert asyncio.run(states()) == {"published", "history"}
