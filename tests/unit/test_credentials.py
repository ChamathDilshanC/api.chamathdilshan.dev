"""
@file test_credentials.py
@description Certificates and digital badges: owner-only CRUD, validation of
dates and links, the public list (published only, newest issue first, no
admin fields), drafts and publishing, owner preview, media usage tracking, the certificates
included in a credential and the default page copy for /credentials.

@author ChamathDilshanC
@created 2026-12-08
@lastModified 2026-12-08
"""

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_sessionmaker
from app.services import media
from tests.unit.test_versions import create, draft, history, preview, publish

ADMIN = "/api/admin"
BADGE = "https://res.cloudinary.com/demo/image/upload/v1/site/aws-ccp-badge.png"


def credential(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "badge",
        "title": "AWS Certified Cloud Practitioner",
        "issuer": "Amazon Web Services",
        "issuerLogo": "https://thesvg.org/icons/aws/default.svg",
        "image": BADGE,
        "issuedOn": "2026-03",
        "expiresOn": "2029-03",
        "credentialId": "ABC-123",
        "credentialUrl": "https://www.credly.com/badges/00000000-0000-0000-0000-000000000000",
        "skills": ["AWS", "Cloud"],
        "description": "Foundational AWS knowledge.",
        "published": True,
    }
    body.update(overrides)
    return body


def public(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/api/credentials")
    assert response.status_code == 200, response.text
    result: list[dict[str, Any]] = response.json()
    return result


def test_managing_credentials_needs_a_session(client: TestClient) -> None:
    assert client.get(f"{ADMIN}/credentials").status_code == 401
    assert client.post(f"{ADMIN}/credentials", json=credential()).status_code == 401
    assert client.put(f"{ADMIN}/credentials/1", json=credential()).status_code == 401
    assert client.delete(f"{ADMIN}/credentials/1").status_code == 401
    assert client.get("/api/preview/credentials").status_code == 401


def test_create_read_update_delete(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential())
    assert made["title"] == "AWS Certified Cloud Practitioner"
    assert made["kind"] == "badge"

    got = signed_in.get(f"{ADMIN}/credentials/{made['id']}")
    assert got.status_code == 200
    assert got.json()["credentialId"] == "ABC-123"

    body = credential(title="AWS Certified Solutions Architect – Associate")
    updated = signed_in.put(f"{ADMIN}/credentials/{made['id']}", json=body)
    assert updated.status_code == 200, updated.text
    assert public(signed_in)[0]["title"] == "AWS Certified Solutions Architect – Associate"

    assert signed_in.delete(f"{ADMIN}/credentials/{made['id']}").status_code == 204
    assert signed_in.get(f"{ADMIN}/credentials/{made['id']}").status_code == 404
    assert public(signed_in) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("expiresOn", "2025-12"),
        ("issuedOn", "2026-13"),
        ("credentialUrl", "javascript:alert(1)"),
        ("image", "data:image/png;base64,AAAA"),
        ("kind", "diploma"),
        ("title", ""),
        ("issuer", ""),
    ],
)
def test_invalid_input_is_refused(signed_in: TestClient, field: str, value: str) -> None:
    response = signed_in.post(f"{ADMIN}/credentials", json=credential(**{field: value}))
    assert response.status_code == 422
    assert signed_in.get(f"{ADMIN}/credentials").json() == []


def test_optional_fields_may_stay_empty(signed_in: TestClient) -> None:
    body = {"title": "Learning Docker", "issuer": "LinkedIn Learning", "issuedOn": "2025-08"}
    made = create(signed_in, "credentials", body)
    assert made["kind"] == "certificate"
    assert made["expiresOn"] is None
    assert made["credentialUrl"] is None
    assert made["image"] is None


def test_public_list_shows_published_newest_first_without_admin_fields(
    signed_in: TestClient,
) -> None:
    create(signed_in, "credentials", credential(title="Older", issuedOn="2024-01"))
    create(signed_in, "credentials", credential(title="Hidden", published=False))
    create(signed_in, "credentials", credential(title="Newest", issuedOn="2026-11"))
    later = credential(title="Same month, added later", issuedOn="2026-11")
    create(signed_in, "credentials", later)

    listed = public(signed_in)
    assert [c["title"] for c in listed] == ["Same month, added later", "Newest", "Older"]
    assert set(listed[0]) == {
        "id", "kind", "title", "issuer", "issuerLogo", "image", "issuedOn", "expiresOn",
        "credentialId", "credentialUrl", "skills", "description", "includes",
    }
    # The admin list keeps hidden ones, in the same order.
    admin = signed_in.get(f"{ADMIN}/credentials").json()
    assert [c["title"] for c in admin][:2] == ["Same month, added later", "Newest"]
    assert len(admin) == 4


def test_skills_are_trimmed_and_unique(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential(skills=["AWS", " aws ", "Cloud  Ops", ""]))
    assert made["skills"] == ["AWS", "Cloud Ops"]


def test_drafts_preview_before_they_show(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential())
    draft(signed_in, "credential", made["id"], credential(title="Renamed"))
    assert public(signed_in)[0]["title"] == "AWS Certified Cloud Practitioner"
    assert preview(signed_in, "credentials")[0]["title"] == "Renamed"

    publish(signed_in, "credential", made["id"])
    assert public(signed_in)[0]["title"] == "Renamed"
    assert [v["data"]["title"] for v in history(signed_in, "credential", made["id"])] == [
        "Renamed",
        "AWS Certified Cloud Practitioner",
    ]


def test_a_new_hidden_credential_can_be_previewed_then_published(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential(published=False))
    assert public(signed_in) == []
    assert [c["title"] for c in preview(signed_in, "credentials")] == [
        "AWS Certified Cloud Practitioner"
    ]
    publish(signed_in, "credential", made["id"])
    assert len(public(signed_in)) == 1

    hidden = signed_in.post(f"{ADMIN}/content/credential/{made['id']}/unpublish")
    assert hidden.status_code == 200
    assert public(signed_in) == []


def test_editor_schema_is_served(signed_in: TestClient) -> None:
    schema = signed_in.get(f"{ADMIN}/schemas/credential")
    assert schema.status_code == 200
    properties = schema.json()["properties"]
    assert properties["skills"]["widget"] == "tags"
    assert {"title", "issuer", "issuedOn"} <= set(schema.json()["required"])


def test_overview_counts_credentials(signed_in: TestClient) -> None:
    create(signed_in, "credentials", credential())
    create(signed_in, "credentials", credential(published=False))
    overview = signed_in.get(f"{ADMIN}/overview").json()
    assert overview["credentials"] == 2
    assert overview["credentialsPublished"] == 1


def test_badge_images_count_as_used_media(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential())

    async def usages() -> list[str]:
        async with get_sessionmaker()() as db:
            refs = await media.references(db)
            return [u.where for u in media.matching(refs, "site/aws-ccp-badge")]

    assert f"credential:{made['id']}" in asyncio.run(usages())


CERT = "https://res.cloudinary.com/demo/image/upload/v1/site/q-developer-cli-certificate.png"


def included(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Amazon Q Developer: Command Line Interface (CLI)",
        "completedOn": "2026-12",
        "image": CERT,
        "url": None,
    }
    body.update(overrides)
    return body


def test_a_badge_lists_its_included_certificates_in_order(signed_in: TestClient) -> None:
    items = [included(), included(title="Setup Amazon Q Developer", image=None, completedOn=None)]
    made = create(signed_in, "credentials", credential(includes=items))
    assert [i["title"] for i in made["includes"]] == [
        "Amazon Q Developer: Command Line Interface (CLI)",
        "Setup Amazon Q Developer",
    ]
    assert public(signed_in)[0]["includes"] == [
        {"title": "Amazon Q Developer: Command Line Interface (CLI)", "completedOn": "2026-12",
         "image": CERT, "url": None},
        {"title": "Setup Amazon Q Developer", "completedOn": None, "image": None, "url": None},
    ]


def test_a_credential_without_included_certificates_lists_none(signed_in: TestClient) -> None:
    body = {"title": "Learning Docker", "issuer": "LinkedIn Learning", "issuedOn": "2025-08"}
    assert create(signed_in, "credentials", body)["includes"] == []
    assert public(signed_in)[0]["includes"] == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", ""),
        ("completedOn", "2026-13"),
        ("image", "data:image/png;base64,AAAA"),
        ("url", "javascript:alert(1)"),
        ("unknown", "x"),
    ],
)
def test_invalid_included_certificates_are_refused(
    signed_in: TestClient, field: str, value: str
) -> None:
    body = credential(includes=[included(**{field: value})])
    assert signed_in.post(f"{ADMIN}/credentials", json=body).status_code == 422


def test_included_certificates_draft_and_publish(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential())
    draft(signed_in, "credential", made["id"], credential(includes=[included()]))
    assert public(signed_in)[0]["includes"] == []
    assert len(preview(signed_in, "credentials")[0]["includes"]) == 1
    publish(signed_in, "credential", made["id"])
    assert len(public(signed_in)[0]["includes"]) == 1


def test_included_certificate_images_count_as_used_media(signed_in: TestClient) -> None:
    made = create(signed_in, "credentials", credential(includes=[included()]))

    async def usages() -> list[str]:
        async with get_sessionmaker()() as db:
            refs = await media.references(db)
            return [u.where for u in media.matching(refs, "site/q-developer-cli-certificate")]

    assert f"credential:{made['id']}" in asyncio.run(usages())


def test_page_copy_has_defaults(client: TestClient) -> None:
    sections = client.get("/api/content").json()["sections"]
    page = sections["v2.page.credentials"]
    assert page["heading"] == "Credentials"
    assert len(page["statement"]) == 2


def test_saving_refreshes_the_credentials_page(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import credentials as service

    flushed: list[tuple[list[str], list[str]]] = []

    async def record(*, tags: list[str], paths: list[str]) -> None:
        flushed.append((tags, paths))

    monkeypatch.setattr(service, "flush_content", record)
    made = create(signed_in, "credentials", credential())
    signed_in.delete(f"{ADMIN}/credentials/{made['id']}")
    assert flushed == [(["credentials"], ["/credentials", "/llms.txt"])] * 2
