"""
@file media_specs.py
@description The Media Requirements Registry: one typed entry per media slot on the
public site. Dimensions and aspect ratios were measured from the editorial
frontend's real containers (see docs/MEDIA_REQUIREMENTS.md). The admin reads this
registry to show requirements beside each upload field, and the API enforces the
mandatory rules before an upload is recorded.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
"""

from dataclasses import dataclass
from typing import Literal

from app.schemas.common import CamelModel

MB = 1024 * 1024

Kind = Literal["image", "video"]

PHOTO = ("jpg", "png", "webp", "avif")
GRAPHIC = ("svg", "png", "webp")
VIDEO = ("mp4", "webm")


@dataclass(frozen=True)
class MediaSpec:
    """Requirements for one media slot.

    `formats`, `max_bytes`, `min_width`, `min_height` and `kinds` are mandatory and
    enforced by the API. Everything else is guidance that produces warnings.
    """

    key: str
    label: str
    purpose: str
    kinds: tuple[Kind, ...]
    formats: tuple[str, ...]
    width: int
    height: int
    min_width: int
    min_height: int
    max_bytes: int
    recommended_bytes: int
    crop: str
    folder: str
    ratio: tuple[int, int] | None = None
    focal_point: str = ""
    transparency: str = ""
    max_duration: int | None = None
    video_notes: str = ""
    mobile: str = ""


def _image(
    key: str,
    label: str,
    purpose: str,
    size: tuple[int, int],
    minimum: tuple[int, int],
    ratio: tuple[int, int] | None,
    crop: str,
    folder: str,
    *,
    formats: tuple[str, ...] = PHOTO,
    max_mb: int = 10,
    recommended_kb: int = 800,
    focal_point: str = "",
    transparency: str = "",
    mobile: str = "",
) -> MediaSpec:
    return MediaSpec(
        key=key,
        label=label,
        purpose=purpose,
        kinds=("image",),
        formats=formats,
        width=size[0],
        height=size[1],
        min_width=minimum[0],
        min_height=minimum[1],
        max_bytes=max_mb * MB,
        recommended_bytes=recommended_kb * 1024,
        crop=crop,
        folder=folder,
        ratio=ratio,
        focal_point=focal_point,
        transparency=transparency,
        mobile=mobile,
    )


_COVER = "Fills its frame; the edges are cropped (never stretched)."

_SPECS: tuple[MediaSpec, ...] = (
    _image(
        "profile.hero",
        "Home hero portrait",
        "Dark, plain-background portrait behind the giant name on the first screen.",
        (2000, 2500),
        # No enforced minimum: the hero is drawn at full height on any shape
        # (frontend #82), so the owner may upload a photo of any size. A small
        # one still gets the "Recommended size" warning, because it is shown
        # across the whole first screen and may look soft.
        (0, 0),
        (4, 5),
        "Any size and shape is accepted. Desktop and tablet show the full height, pinned to "
        "the right; the left stays dark for the name. A wider photo is cropped from the left, "
        "never stretched.",
        "portfolio-v2/home/hero",
        recommended_kb=1200,
        focal_point="Keep the face in the upper half. Use a black background so the photo's "
        "edge blends into the page.",
        mobile="Phones fill the screen and crop the sides to about 9:19; keep the face central.",
    ),
    _image(
        "profile.about",
        "About portrait",
        "Portrait beside the “I’m” block on the home page, and the tall panel on the About page.",
        (1600, 1750),
        (840, 920),
        (42, 46),
        _COVER + " The About page panel is about 3:4 on desktop.",
        "portfolio-v2/about",
        focal_point="Default focus is 50% x 25% (50% x 20% on the About page).",
        mobile="The About panel is about 0.6:1 on phones and 0.4:1 on tablets; keep the face "
        "high and central.",
    ),
    _image(
        "profile.quote",
        "Quote portrait",
        "Square image inside the lime quote block.",
        (1600, 1600),
        (900, 900),
        (1, 1),
        _COVER,
        "portfolio-v2/home/sections",
    ),
    _image(
        "profile.contact",
        "Contact background",
        "Full-bleed image behind the Contact page, shown in dark monochrome.",
        (2560, 1440),
        (1600, 1000),
        (16, 9),
        _COVER,
        "portfolio-v2/contact",
        recommended_kb=1200,
        mobile="Phones crop to a tall slice from the centre; keep the subject central.",
    ),
    _image(
        "profile.avatar",
        "Author avatar",
        "Small portrait in article bylines.",
        (800, 1000),
        (400, 500),
        (4, 5),
        _COVER,
        "portfolio-v2/about",
        recommended_kb=200,
        focal_point="Default focus is 50% x 20%.",
    ),
    _image(
        "brand.logo",
        "Header logo",
        "Replaces the text wordmark in the header. The header blends by difference, "
        "so use white artwork on a transparent background.",
        (880, 240),
        (180, 48),
        None,
        "Shown at its own proportions, about 34px tall.",
        "portfolio-v2/branding",
        formats=GRAPHIC,
        max_mb=1,
        recommended_kb=40,
        transparency="Required: white on transparent.",
    ),
    _image(
        "brand.signature",
        "Handwritten signature",
        "Signature under the About block on the home page.",
        (436, 112),
        (200, 50),
        None,
        "Shown at its own proportions, about 150px wide.",
        "portfolio-v2/branding",
        formats=GRAPHIC,
        max_mb=1,
        recommended_kb=40,
        transparency="Required: white ink on transparent.",
    ),
    _image(
        "home.statement",
        "Statement image",
        "Square image beside the opening statement.",
        (1600, 1600),
        (900, 900),
        (1, 1),
        _COVER,
        "portfolio-v2/home/sections",
    ),
    _image(
        "home.principles",
        "Principles image",
        "Left half of the principles split screen.",
        (1600, 2000),
        (1000, 1250),
        (4, 5),
        _COVER,
        "portfolio-v2/home/sections",
        focal_point="Default focus is 50% x 30%.",
        mobile="Phones and tablets show a full-height slice of about 9:19 to 2:5; keep the "
        "subject central.",
    ),
    _image(
        "home.principles-panel",
        "Principles panel image",
        "Dark image behind the right-hand panel statement.",
        (1600, 2000),
        (900, 1100),
        (4, 5),
        _COVER,
        "portfolio-v2/home/sections",
        mobile="Phones and tablets show a full-height slice of about 9:19 to 2:5; keep the "
        "subject central.",
    ),
    _image(
        "home.settle",
        "Full-width band image",
        "Full-bleed dark band behind the “some builds ship” statement.",
        (2560, 1440),
        (1600, 900),
        (16, 9),
        _COVER,
        "portfolio-v2/home/sections",
        recommended_kb=1200,
        mobile="Tablets crop it to about 1:1 and phones to about 2:5, from the centre.",
    ),
    _image(
        "home.selected-cover",
        "Selected work, right image (top)",
        "Top half of the right side of the lime Selected work section.",
        (2400, 1600),
        # No enforced minimum, as for the hero: the owner may use any photo; a
        # small one gets the "Recommended size" advice instead.
        (0, 0),
        (3, 2),
        _COVER + " Desktop shows about 3:2 to 2:1; tablets about 3:1.",
        "portfolio-v2/home/sections",
        mobile="Phones show a band of about 2:1; keep the subject central.",
    ),
    _image(
        "home.selected-detail",
        "Selected work, right image (bottom)",
        "Bottom half of the right side of the lime Selected work section.",
        (2400, 1600),
        (0, 0),
        (3, 2),
        _COVER + " Desktop shows about 3:2 to 2:1; tablets about 3:1.",
        "portfolio-v2/home/sections",
        mobile="Phones show a band of about 2:1; keep the subject central.",
    ),
    _image(
        "home.unknown",
        "Debugging split image",
        "Tall image in the “debugging the unknown” split.",
        (1600, 2000),
        (1000, 1250),
        (4, 5),
        _COVER,
        "portfolio-v2/home/sections",
        focal_point="Default focus is 50% x 20%.",
        mobile="Phones and tablets show a full-height slice of about 9:19 to 2:5; keep the "
        "subject central.",
    ),
    _image(
        "home.unknown-detail",
        "Debugging detail image",
        "Small offset image under the split.",
        (1000, 1200),
        (600, 720),
        (5, 6),
        _COVER,
        "portfolio-v2/home/sections",
        recommended_kb=300,
    ),
    _image(
        "project.cover",
        "Project hero",
        "Full-screen image behind the case-study title, and the home spotlight.",
        (2560, 1440),
        (1600, 900),
        (16, 9),
        _COVER + " The home spotlight crops it to about 4:5.",
        "portfolio-v2/projects",
        recommended_kb=1200,
        mobile="Phones show a full-height slice of about 9:19 from the centre.",
    ),
    _image(
        "project.thumbnail",
        "Project card image",
        "Cards on /work, the home gallery and selected work, testimonials and “More projects”.",
        (2000, 2000),
        (1000, 1000),
        (1, 1),
        "Fills each card and crops the edges: about 1:1 on /work, 2:3 to 9:16 in the home "
        "gallery, 3:4 in selected work, 4:5 in testimonials and 16:9 in “More projects”.",
        "portfolio-v2/projects",
        recommended_kb=900,
        mobile="On phones /work shows it full screen (about 9:19); keep the subject central.",
    ),
    _image(
        "project.gallery",
        "Project gallery image",
        "Screenshots in the case study, anchored to the top. The first one also fills the "
        "home spotlight card.",
        (2400, 1600),
        (1200, 800),
        (3, 2),
        "Fills a 3:2 frame anchored to the top edge; the home spotlight card crops the first "
        "image to 4:5. Videos use the landscape video requirements.",
        "portfolio-v2/projects",
    ),
    _image(
        "article.cover",
        "Article cover",
        "Article hero, the Thoughts list and “More thoughts” rows.",
        (1920, 1080),
        (1280, 720),
        (16, 9),
        _COVER + " The Thoughts list crops it to about 4:3. A video cover uses the landscape "
        "video requirements.",
        "portfolio-v2/thoughts",
    ),
    _image(
        "article.inline",
        "Article image",
        "Square image inside an article body.",
        (1600, 1600),
        (800, 800),
        (1, 1),
        _COVER,
        "portfolio-v2/thoughts",
    ),
    _image(
        "article.body",
        "Image in the rich article body",
        "Placed in the text column by the rich text editor.",
        (1600, 1000),
        (800, 300),
        None,
        "Shown whole at its own shape, scaled to the text column. Never cropped.",
        "portfolio-v2/thoughts",
    ),
    _image(
        "seo.social",
        "Social sharing image",
        "Open Graph and Twitter card image.",
        (1200, 630),
        (1200, 630),
        (40, 21),
        "Social networks crop other ratios.",
        "portfolio-v2/seo",
        formats=("png", "jpg"),
        max_mb=5,
        recommended_kb=300,
    ),
    MediaSpec(
        key="video.landscape",
        label="Landscape showcase video",
        purpose="Article covers, videos inside articles, About page videos and project media.",
        kinds=("video",),
        formats=VIDEO,
        width=1920,
        height=1080,
        min_width=1280,
        min_height=720,
        max_bytes=100 * MB,
        recommended_bytes=12 * MB,
        crop="Covers fill a 16:9 frame and crop the edges. Videos inside an article or on the "
        "About page are shown whole in a 16:9 player; other shapes get bars.",
        folder="portfolio-v2/videos",
        ratio=(16, 9),
        max_duration=60,
        video_notes="Covers play muted and looped, paused on a still frame for visitors who "
        "prefer reduced motion; other videos play with controls. Cloudinary converts the "
        "video for each browser, so H.264 MP4 or VP9 WebM at 30 fps is enough.",
    ),
)

MEDIA_SPECS: dict[str, MediaSpec] = {spec.key: spec for spec in _SPECS}

# How far an upload's aspect ratio may drift before a cropping warning.
RATIO_TOLERANCE = 0.04


class MediaSpecOut(CamelModel):
    """The registry entry as the admin receives it."""

    key: str
    label: str
    purpose: str
    kinds: list[Kind]
    formats: list[str]
    width: int
    height: int
    min_width: int
    min_height: int
    max_bytes: int
    recommended_bytes: int
    crop: str
    folder: str
    ratio: list[int] | None
    focal_point: str
    transparency: str
    max_duration: int | None
    video_notes: str
    mobile: str


def spec_out(spec: MediaSpec) -> MediaSpecOut:
    """Serialise a registry entry for the API."""
    data = dict(spec.__dict__)
    data["kinds"] = list(spec.kinds)
    data["formats"] = list(spec.formats)
    data["ratio"] = list(spec.ratio) if spec.ratio else None
    return MediaSpecOut.model_validate(data)


@dataclass(frozen=True)
class MediaFacts:
    """What is actually known about an uploaded file."""

    kind: str
    format: str
    bytes: int
    width: int | None
    height: int | None
    duration: float | None = None


@dataclass(frozen=True)
class MediaReport:
    """Mandatory failures (`errors`) and advice (`warnings`) for one file."""

    errors: list[str]
    warnings: list[str]


def check_media(spec: MediaSpec, facts: MediaFacts) -> MediaReport:
    """Compare a file with a slot's requirements.

    Args:
        spec: The slot being filled.
        facts: Properties of the file, ideally read from Cloudinary.

    Returns:
        Errors that must block the upload, and warnings that only inform.

    Example:
        >>> check_media(MEDIA_SPECS["seo.social"],
        ...     MediaFacts("image", "png", 90_000, 1200, 630)).errors
        []
    """
    errors: list[str] = []
    warnings: list[str] = []
    fmt = "jpg" if facts.format.lower() == "jpeg" else facts.format.lower()

    if facts.kind not in spec.kinds:
        errors.append(f"{spec.label} accepts {' or '.join(spec.kinds)} files, not {facts.kind}.")
        return MediaReport(errors, warnings)
    if fmt not in spec.formats:
        errors.append(f"{fmt.upper()} is not allowed here. Use {', '.join(spec.formats).upper()}.")
    if facts.bytes > spec.max_bytes:
        errors.append(
            f"The file is {facts.bytes / MB:.1f} MB; the limit is {spec.max_bytes // MB} MB."
        )
    elif facts.bytes > spec.recommended_bytes:
        warnings.append(
            f"Large file ({facts.bytes / MB:.1f} MB). "
            f"Aim for about {spec.recommended_bytes // 1024} KB or less."
        )

    # Vector artwork has no meaningful pixel size.
    if fmt != "svg" and facts.width and facts.height:
        if facts.width < spec.min_width or facts.height < spec.min_height:
            errors.append(
                f"{facts.width}×{facts.height} is below the minimum "
                f"{spec.min_width}×{spec.min_height}."
            )
        elif facts.width < spec.width or facts.height < spec.height:
            warnings.append(f"Recommended size is {spec.width}×{spec.height}.")
        if spec.ratio:
            wanted = spec.ratio[0] / spec.ratio[1]
            if abs(facts.width / facts.height - wanted) / wanted > RATIO_TOLERANCE:
                warnings.append(
                    f"Aspect ratio differs from {spec.ratio[0]}:{spec.ratio[1]}; "
                    "the edges will be cropped."
                )

    if spec.max_duration and facts.duration and facts.duration > spec.max_duration:
        warnings.append(
            f"The video runs {facts.duration:.0f}s; "
            f"{spec.max_duration}s or less is recommended."
        )
    return MediaReport(errors, warnings)
