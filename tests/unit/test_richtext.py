"""
@file test_richtext.py
@description The article body: what survives validation, what is refused, and
that existing articles and drafts keep working.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.schemas.richtext import clean_document, youtube_id
from tests.unit.test_versions import article, create, draft, publish


def doc(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"type": "doc", "content": list(blocks)}


def paragraph(text: str, *marks: dict[str, Any]) -> dict[str, Any]:
    run: dict[str, Any] = {"type": "text", "text": text}
    if marks:
        run["marks"] = list(marks)
    return {"type": "paragraph", "content": [run]}


def link(href: str) -> dict[str, Any]:
    return {"type": "link", "attrs": {"href": href, "onclick": "alert(1)", "class": "x"}}


def test_supported_content_survives_and_extra_attributes_do_not() -> None:
    cleaned = clean_document(
        doc(
            {"type": "heading", "attrs": {"level": 1, "id": "x"}, "content": [
                {"type": "text", "text": "Title"}]},
            paragraph("site", link("https://example.com/")),
            {"type": "codeBlock", "attrs": {"language": "python"}, "content": [
                {"type": "text", "text": "print(1)", "marks": [{"type": "bold"}]}]},
            {"type": "table", "content": [{"type": "tableRow", "content": [
                {"type": "tableHeader", "attrs": {"colspan": 999}, "content": [paragraph("a")]}]}]},
            {"type": "image", "attrs": {"src": "https://res.cloudinary.com/a.png",
                                        "onerror": "alert(1)"}},
        )
    )
    assert cleaned is not None
    heading, text, code, table, image = cleaned["content"]
    assert heading["attrs"] == {"level": 2}
    assert text["content"][0]["marks"] == [
        {"type": "link", "attrs": {"href": "https://example.com/"}}
    ]
    assert "marks" not in code["content"][0]
    assert table["content"][0]["content"][0]["attrs"]["colspan"] == 20
    assert set(image["attrs"]) == {"src", "alt", "title", "width", "height"}


@pytest.mark.parametrize(
    "block",
    [
        paragraph("x", link("javascript:alert(1)")),
        paragraph("x", link("JavaScript:alert(1)")),
        paragraph("x", link("data:text/html,<script>")),
        paragraph("x", link("//evil.example")),
        paragraph("x", link("/\\evil.example")),
        paragraph("x", {"type": "textStyle", "attrs": {"color": "red"}}),
        {"type": "image", "attrs": {"src": "data:image/svg+xml,<svg onload=alert(1)>"}},
        {"type": "video", "attrs": {"src": "javascript:alert(1)"}},
        {"type": "youtube", "attrs": {"src": "https://evil.example/watch?v=dQw4w9WgXcQ"}},
        {"type": "iframe", "attrs": {"src": "https://evil.example"}},
        {"type": "html", "content": []},
        {"type": "text", "text": "loose"},
    ],
)
def test_unsafe_or_unknown_content_is_refused(block: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="article body"):
        clean_document(doc(block))


def test_limits_hold() -> None:
    nested: dict[str, Any] = paragraph("deep")
    for _ in range(20):
        nested = {"type": "blockquote", "content": [nested]}
    with pytest.raises(ValueError, match="too large"):
        clean_document(doc(nested))
    with pytest.raises(ValueError, match="too long"):
        clean_document(doc(paragraph("a" * 200_001)))


def test_empty_documents_mean_no_body() -> None:
    assert clean_document(doc({"type": "paragraph"})) is None
    assert clean_document({"type": "doc"}) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        "https://youtube.com/shorts/dQw4w9WgXcQ",
    ],
)
def test_youtube_addresses(url: str) -> None:
    assert youtube_id(url) == "dQw4w9WgXcQ"


def test_a_body_is_drafted_published_and_served(signed_in: TestClient) -> None:
    sections = [{"title": "Old", "paragraphs": ["Kept **as** written"]}]
    made = create(signed_in, "posts", article(sections=sections))
    assert signed_in.get("/api/posts").json()[0]["body"] is None

    body = doc(paragraph("Rich"))
    draft(signed_in, "post", made["id"], article(sections=sections, body=body))
    assert signed_in.get("/api/posts").json()[0]["body"] is None
    publish(signed_in, "post", made["id"])
    served = signed_in.get("/api/posts").json()[0]
    assert served["body"] == body
    assert served["sections"][0]["paragraphs"] == ["Kept **as** written"]


def test_unsafe_bodies_never_reach_storage(signed_in: TestClient) -> None:
    unsafe = doc(paragraph("x", link("javascript:alert(1)")))
    response = signed_in.post("/api/admin/posts", json=article(body=unsafe))
    assert response.status_code == 422
    made = create(signed_in, "posts", article())
    refused = signed_in.put(f"/api/admin/content/post/{made['id']}/draft",
                            json=article(body=unsafe))
    assert refused.status_code == 422
