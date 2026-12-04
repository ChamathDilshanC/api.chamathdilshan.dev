"""
@file richtext.py
@description The rich text document an article body is stored as (the editor's
JSON tree, not HTML). Only listed node types, marks and attributes survive, and
every address is checked, so stored content cannot carry script.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

from app.schemas.common import _check_href, _check_media_url

MAX_NODES = 5000
MAX_DEPTH = 14
MAX_TEXT = 200_000
MAX_URL = 1000

_LANGUAGE = re.compile(r"^[A-Za-z0-9+#.-]{1,30}$")
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")

_SIMPLE_MARKS = {"bold", "italic", "underline", "strike", "code"}
_INLINE = {"text", "hardBreak"}
_BLOCKS = {
    "paragraph", "heading", "bulletList", "orderedList", "blockquote", "codeBlock",
    "horizontalRule", "table", "image", "video", "youtube",
}
# What each container may hold.
_CHILDREN: dict[str, set[str]] = {
    "doc": _BLOCKS,
    "paragraph": _INLINE,
    "heading": _INLINE,
    "bulletList": {"listItem"},
    "orderedList": {"listItem"},
    "listItem": _BLOCKS,
    "blockquote": _BLOCKS,
    "codeBlock": {"text"},
    "table": {"tableRow"},
    "tableRow": {"tableCell", "tableHeader"},
    "tableCell": _BLOCKS,
    "tableHeader": _BLOCKS,
}


@dataclass
class _Budget:
    nodes: int = 0
    text: int = 0


def youtube_id(url: str) -> str | None:
    """The video id of a YouTube address, or None for anything else."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"}:
        return None
    host = (parts.hostname or "").removeprefix("www.")
    found = ""
    if host == "youtu.be":
        found = parts.path.strip("/")
    elif host in {"youtube.com", "m.youtube.com", "youtube-nocookie.com"}:
        if parts.path == "/watch":
            found = parse_qs(parts.query).get("v", [""])[0]
        else:
            match = re.match(r"^/(?:embed|shorts|live)/([^/]+)/?$", parts.path)
            found = match.group(1) if match else ""
    return found if _VIDEO_ID.match(found) else None


def _fail(message: str) -> ValueError:
    return ValueError(f"The article body {message}.")


def _string(value: object, limit: int = 300) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _number(value: object, low: int, high: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return min(max(value, low), high)


def _size(value: object) -> int | None:
    """A pixel dimension recorded when the file was picked, if plausible."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 20_000:
        return None
    return value


def _address(value: object, check: Any, what: str) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_URL:
        raise _fail(f"has a {what} without a usable address")
    try:
        result: str = check(value.strip())
    except ValueError as exc:
        raise _fail(f"has a {what} whose address {exc}") from exc
    return result


def _marks(raw: object) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 8:
        raise _fail("has malformed formatting")
    marks: list[dict[str, Any]] = []
    for mark in raw:
        kind = mark.get("type") if isinstance(mark, dict) else None
        if kind in _SIMPLE_MARKS:
            marks.append({"type": kind})
        elif kind == "link":
            attrs = mark.get("attrs") or {}
            href = _address(
                attrs.get("href") if isinstance(attrs, dict) else None, _check_href, "link"
            )
            marks.append({"type": "link", "attrs": {"href": href}})
        else:
            raise _fail(f"uses unsupported formatting ({kind!s:.30})")
    return marks


def _attrs(kind: str, attrs: dict[str, Any]) -> dict[str, Any]:
    """The attributes kept for one node type; everything else is dropped."""
    if kind == "heading":
        return {"level": _number(attrs.get("level"), 2, 4, 2)}
    if kind == "orderedList":
        return {"start": _number(attrs.get("start"), 1, 9999, 1)}
    if kind == "codeBlock":
        language = attrs.get("language")
        valid = isinstance(language, str) and _LANGUAGE.match(language)
        return {"language": language if valid else None}
    if kind in {"tableCell", "tableHeader"}:
        widths = attrs.get("colwidth")
        return {
            "colspan": _number(attrs.get("colspan"), 1, 20, 1),
            "rowspan": _number(attrs.get("rowspan"), 1, 50, 1),
            "colwidth": [_number(w, 0, 4000, 0) for w in widths[:20]]
            if isinstance(widths, list)
            else None,
        }
    if kind == "image":
        return {
            "src": _address(attrs.get("src"), _check_media_url, "image"),
            "alt": _string(attrs.get("alt")),
            "title": _string(attrs.get("title")) or None,
            "width": _size(attrs.get("width")),
            "height": _size(attrs.get("height")),
        }
    if kind == "video":
        poster = attrs.get("poster")
        return {
            "src": _address(attrs.get("src"), _check_media_url, "video"),
            "poster": _address(poster, _check_media_url, "video poster") if poster else None,
            "alt": _string(attrs.get("alt")),
            "width": _size(attrs.get("width")),
            "height": _size(attrs.get("height")),
        }
    if kind == "youtube":
        src = attrs.get("src")
        found = youtube_id(src) if isinstance(src, str) else None
        if not found:
            raise _fail("has an embed that is not a YouTube video")
        return {
            "src": f"https://www.youtube.com/watch?v={found}",
            "start": _number(attrs.get("start"), 0, 86_400, 0),
        }
    return {}


def _node(raw: object, allowed: set[str], depth: int, budget: _Budget) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _fail("is malformed")
    kind = raw.get("type")
    if not isinstance(kind, str) or kind not in allowed:
        raise _fail(f"cannot contain this block here ({kind!s:.30})")
    budget.nodes += 1
    if budget.nodes > MAX_NODES or depth > MAX_DEPTH:
        raise _fail("is too large or nested too deeply")

    if kind == "text":
        text = raw.get("text")
        if not isinstance(text, str) or not text:
            raise _fail("has an empty text run")
        budget.text += len(text)
        if budget.text > MAX_TEXT:
            raise _fail("is too long")
        marks = _marks(raw.get("marks"))
        return {"type": "text", "text": text, **({"marks": marks} if marks else {})}

    result: dict[str, Any] = {"type": kind}
    given = raw.get("attrs")
    attrs = _attrs(kind, given if isinstance(given, dict) else {})
    if attrs:
        result["attrs"] = attrs
    children = raw.get("content")
    if children is not None:
        if not isinstance(children, list) or (children and kind not in _CHILDREN):
            raise _fail("is malformed")
        if children:
            result["content"] = [
                _node(child, _CHILDREN[kind], depth + 1, budget) for child in children
            ]
            if kind == "codeBlock":
                # Code is plain text.
                for child in result["content"]:
                    child.pop("marks", None)
    return result


def clean_document(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Returns the document with only supported content, or None when it is empty.

    Raises:
        ValueError: for unknown blocks or formatting, unsafe addresses, or a
            document beyond the size limits.
    """
    document = _node(raw, {"doc"}, 0, _Budget())
    blocks = document.get("content", [])
    if all(b["type"] == "paragraph" and not b.get("content") for b in blocks):
        return None
    return document
