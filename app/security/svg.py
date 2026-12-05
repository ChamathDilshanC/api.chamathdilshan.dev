"""
@file svg.py
@description Refuses SVG files that could run script or reach outside themselves.
SVG is XML that browsers execute when opened directly, so only inert artwork is
accepted.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

import re
import xml.etree.ElementTree as ET

MAX_SVG_BYTES = 1024 * 1024

_FORBIDDEN_TAGS = {
    "script",
    "foreignobject",
    "iframe",
    "embed",
    "object",
    "audio",
    "video",
    "handler",
    "listener",
    "set",
}
_SAFE_LINK = re.compile(r"^(#|data:image/(png|jpeg|webp);)", re.IGNORECASE)
_CSS_ESCAPE = re.compile(r"@import|javascript:|expression\(|url\(\s*['\"]?(?!\s*#)", re.IGNORECASE)


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1].lower()


def svg_problems(source: str) -> list[str]:
    """List the reasons an SVG document is unsafe.

    Args:
        source: The file's text.

    Returns:
        Human-readable reasons; empty when the artwork is inert.

    Example:
        >>> svg_problems('<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>')
        []
    """
    if len(source.encode()) > MAX_SVG_BYTES:
        return ["The SVG is larger than 1 MB."]
    # Document types can define entities that expand without limit; none are needed.
    if re.search(r"<!(DOCTYPE|ENTITY)", source, re.IGNORECASE):
        return ["SVG files with a DOCTYPE or entity declarations are not accepted."]
    try:
        root = ET.fromstring(source)  # noqa: S314 — DTDs are rejected above
    except ET.ParseError:
        return ["The file is not well-formed SVG."]
    if _local(root.tag) != "svg":
        return ["The file is not an SVG image."]

    problems: set[str] = set()
    for element in root.iter():
        tag = _local(element.tag)
        if tag in _FORBIDDEN_TAGS:
            problems.add(f"<{tag}> elements are not allowed.")
        if tag == "style" and _CSS_ESCAPE.search(element.text or ""):
            problems.add("Style sheets may not import or link to other resources.")
        for name, value in element.attrib.items():
            attribute = _local(name)
            if attribute.startswith("on"):
                problems.add("Event handler attributes are not allowed.")
            elif attribute in {"href", "src"} and not _SAFE_LINK.match(value.strip()):
                problems.add("Links to other resources are not allowed.")
            elif _CSS_ESCAPE.search(value):
                problems.add("Styles may not link to other resources.")
    return sorted(problems)
