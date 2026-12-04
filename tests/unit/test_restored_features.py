"""
@file test_restored_features.py
@description The assistant switch, the editorial chat context and server-side
delivery of protected documents.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.chat import routes as chat_routes
from app.integrations.cloudinary import CloudinaryError
from app.schemas.editorial import ChatSettings, EditorialTestimonials
from app.schemas.entities import ExperienceDocumentIn
from app.services import documents


def test_chat_settings_default_to_on_and_testimonials_start_empty() -> None:
    assert ChatSettings().enabled is True
    assert EditorialTestimonials(heading=["What people", "say"]).items == []


def test_the_owner_can_turn_the_assistant_off(signed_in: TestClient) -> None:
    saved = signed_in.put(
        "/api/admin/sections/v2.chat",
        json=ChatSettings(enabled=False).model_dump(by_alias=True),
    )
    assert saved.status_code == 200, saved.text
    for site in ("classic", "editorial"):
        refused = signed_in.post("/api/chat", json={"message": "Hello", "site": site})
        assert refused.status_code == 404


def test_editorial_context_reads_the_editorial_sections() -> None:
    context = chat_routes._editorial_context(
        {"sections": {"v2.profile": {"name": "Owner", "portraits": {"hero": "x"}},
                      "site": {"name": "Classic"}}},
        [], [], [],
        [{"company": "Acme", "documents": [{"id": "secret-doc"}], "roles": []}],
    )
    assert "Owner" in context
    assert "Classic" not in context
    assert "secret-doc" not in context
    assert "portraits" not in context


def test_unknown_chat_site_is_rejected(client: TestClient) -> None:
    response = client.post("/api/chat", json={"message": "Hi", "site": "other"})
    assert response.status_code == 422


DOCUMENT = ExperienceDocumentIn(
    id="abc123def456ghi7", label="Letter", public_id="site/experience/letter", version=1,
    resource_type="image", format="png", pages=1, bytes=10, original_filename="letter.png",
)


def _serve(monkeypatch: pytest.MonkeyPatch, response: httpx.Response) -> None:
    real = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        return real(transport=httpx.MockTransport(lambda _: response), **kwargs)

    monkeypatch.setattr(documents.httpx, "AsyncClient", client)
    monkeypatch.setattr(documents, "delivery_url", lambda _: "https://cdn.test/s--secret--/a.png")


def test_fetch_returns_the_image_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, httpx.Response(200, content=b"img", headers={"content-type": "image/webp"}))
    assert asyncio.run(documents.fetch(DOCUMENT)) == (b"img", "image/webp")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(302, headers={"location": "https://elsewhere.test/"}),
        httpx.Response(200, content=b"<script>", headers={"content-type": "text/html"}),
        httpx.Response(200, content=b"<svg/>", headers={"content-type": "image/svg+xml"}),
    ],
)
def test_fetch_refuses_anything_but_an_image(
    monkeypatch: pytest.MonkeyPatch, response: httpx.Response
) -> None:
    _serve(monkeypatch, response)
    with pytest.raises(CloudinaryError) as raised:
        asyncio.run(documents.fetch(DOCUMENT))
    assert "secret" not in str(raised.value)


def test_fetch_stops_at_the_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    big = httpx.Response(200, content=b"x" * 20, headers={"content-type": "image/png"})
    _serve(monkeypatch, big)
    monkeypatch.setattr(documents, "MAX_DOCUMENT_BYTES", 10)
    with pytest.raises(CloudinaryError):
        asyncio.run(documents.fetch(DOCUMENT))
