"""Request / response models for projects, journal posts, skills, experience and media."""

from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, ValidationInfo, field_validator, model_validator

from app.schemas.common import (
    BrandIconUrl,
    CamelModel,
    Copy,
    ExternalUrl,
    ImageRef,
    ImageUrl,
    Line,
    MediaItem,
    Short,
    Slug,
    Stat,
    widget,
)
from app.schemas.richtext import clean_document

# --- projects -----------------------------------------------------------------


class ProjectIn(CamelModel):
    title: Annotated[str, Field(min_length=1, max_length=120)]
    slug: Slug | None = Field(
        default=None, description="Leave empty to create it from the title."
    )
    category: Short = ""
    year: Annotated[str, Field(max_length=10)] = ""
    summary: Line = Field(default="", description="One sentence shown in the case-study hero.")
    thumbnail: ImageRef | None = Field(
        default=None,
        title="Thumbnail",
        description="Card image used on the home page, /work, testimonials and “More projects”.",
        json_schema_extra={"mediaSpec": "project.thumbnail"},
    )
    hero: MediaItem | None = Field(
        default=None,
        title="Hero media",
        description="Image or video behind the case-study title. Falls back to the thumbnail.",
        json_schema_extra={"mediaSpec": "project.cover"},
    )
    intro: Copy = Field(default="", description="The large statement under “The Project”.")
    discover: Copy = ""
    explore: Copy = ""
    results: Annotated[list[Stat], Field(max_length=8)] = []
    gallery: Annotated[
        list[MediaItem],
        Field(
            max_length=40,
            description="Images and videos shown down the case study, in this order.",
            json_schema_extra=widget("gallery", mediaSpec="project.gallery"),
        ),
    ] = []
    tech: Annotated[
        list[Annotated[str, Field(max_length=40)]],
        Field(max_length=30, title="Tech stack", json_schema_extra=widget("tags")),
    ] = []
    live_url: ExternalUrl | None = Field(default=None, title="Live site URL")
    repo_url: ExternalUrl | None = Field(default=None, title="Source code URL")
    youtube_url: ExternalUrl | None = Field(
        default=None,
        title="YouTube video URL",
        description="Optional YouTube walkthrough shown before the repositories section.",
    )
    template: Annotated[
        Literal[
            "legacy",
            "minimal-case-study",
            "editorial-technical-story",
            "product-showcase",
            "architecture-deep-dive",
            "opensource-showcase",
        ],
        Field(json_schema_extra=widget("project-template")),
    ] = "legacy"
    template_config: dict[str, Any] = {}
    studio_content: Annotated[
        dict[str, Any],
        Field(json_schema_extra=widget("project-content")),
    ] = {}
    seo: dict[str, Any] = {}
    repositories: list[dict[str, Any]] = []
    featured: bool = Field(default=True, description="Show in Selected Work on the home page.")
    published: bool = Field(default=False, description="Visible on the public site.")
    archived: bool = Field(
        default=False, description="Put away. Archiving also takes the project off the site."
    )

    @model_validator(mode="after")
    def _publishable(self) -> Self:
        # Images are optional: a project may go live with only its words (for
        # example straight from a GitHub import) and get its pictures later.
        if self.archived:
            self.published = False
        return self


class ProjectOut(ProjectIn):
    id: int
    slug: str
    sort_order: int
    created_at: datetime
    updated_at: datetime


class ProjectPublic(CamelModel):
    slug: str
    title: str
    category: str
    year: str
    summary: str
    # None until the owner adds images; the site then shows empty frames.
    thumbnail: ImageRef | None = None
    hero: MediaItem | None = None
    intro: str
    discover: str
    explore: str
    results: list[Stat]
    gallery: list[MediaItem]
    tech: list[str]
    live_url: str | None
    repo_url: str | None
    youtube_url: str | None
    featured: bool
    template: str = "legacy"
    template_config: dict[str, Any] = {}
    studio_content: dict[str, Any] = {}
    seo: dict[str, Any] = {}
    repositories: list[dict[str, Any]] = []


# --- journal posts ------------------------------------------------------------


class PostSectionIn(CamelModel):
    title: Short
    paragraphs: Annotated[
        list[Annotated[str, Field(max_length=5000)]],
        Field(
            max_length=50,
            description="Separate paragraphs with an empty line.",
            json_schema_extra=widget("paragraphs"),
        ),
    ] = []
    images: Annotated[
        list[ImageRef],
        Field(
            max_length=2,
            description="One full-width image or two side by side.",
            json_schema_extra={"mediaSpec": "article.inline"},
        ),
    ] = []
    videos: Annotated[
        list[MediaItem],
        Field(
            max_length=2,
            description="Videos shown after the section images.",
            json_schema_extra={"mediaSpec": "video.landscape"},
        ),
    ] = []

    @field_validator("videos")
    @classmethod
    def _videos_only(cls, value: list[MediaItem]) -> list[MediaItem]:
        if any(item.kind != "video" for item in value):
            raise ValueError("Section videos must have kind video.")
        return value


class PostIn(CamelModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    slug: Slug | None = Field(default=None, description="Leave empty to create it from the title.")
    category: Short = ""
    date: date
    excerpt: Line = ""
    tags: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=40)]],
        Field(
            max_length=12,
            description="Used to suggest related articles.",
            json_schema_extra=widget("tags"),
        ),
    ] = []
    cover: MediaItem | None = Field(
        default=None, json_schema_extra={"mediaSpec": "article.cover"}
    )
    body: dict[str, Any] | None = Field(
        default=None,
        title="Article body",
        description="Rich text. While it is filled in, it replaces the classic sections.",
        json_schema_extra=widget("richtext"),
    )
    sections: Annotated[
        list[PostSectionIn],
        Field(max_length=40, title="Classic sections"),
    ] = []
    published: bool = False

    @field_validator("body")
    @classmethod
    def _safe_body(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if value is None else clean_document(value)

    @model_validator(mode="after")
    def _publishable(self) -> Self:
        if self.published and self.cover is None:
            raise ValueError("Add a cover image before publishing the article.")
        return self


class PostOut(PostIn):
    id: int
    slug: str
    created_at: datetime
    updated_at: datetime


class PostSectionPublic(CamelModel):
    title: str
    paragraphs: list[str]
    images: list[ImageRef]
    videos: list[MediaItem] = []


class PostPublic(CamelModel):
    slug: str
    title: str
    category: str
    date: date
    excerpt: str
    tags: list[str] = []
    cover: MediaItem
    sections: list[PostSectionPublic]
    body: dict[str, Any] | None = None


# --- skills -------------------------------------------------------------------


class SkillIn(CamelModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]
    category: Annotated[str, Field(max_length=60)] = Field(
        default="", description="e.g. Frontend, Backend, Cloud, Tools."
    )
    icon: BrandIconUrl | None = Field(
        default=None,
        description="Shown under the name. Search theSVG by name, or paste any image URL.",
    )
    featured: bool = Field(
        default=True, description="Show in the scrolling strip on the home page."
    )
    visible: bool = Field(default=True, description="Show in the Stack grid on the about page.")


class SkillOut(SkillIn):
    id: int
    sort_order: int
    created_at: datetime
    updated_at: datetime


class SkillPublic(CamelModel):
    name: str
    category: str
    icon: str | None
    featured: bool
    visible: bool


# --- work experience ----------------------------------------------------------

EmploymentType = Literal[
    "Full-time", "Part-time", "Contract", "Freelance", "Internship", "Self-employed"
]
DocumentFormat = Literal["png"]
Month = Annotated[
    str,
    Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", json_schema_extra={"format": "month"}),
]


class ExperienceDocumentIn(CamelModel):
    """A protected Cloudinary asset attached to one employer."""

    id: Annotated[str, Field(min_length=12, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")]
    label: Annotated[str, Field(min_length=1, max_length=80)] = "Service letter"
    public_id: Annotated[
        str,
        Field(min_length=1, max_length=300, pattern=r"^[A-Za-z0-9_./-]+$"),
    ]
    version: Annotated[int, Field(ge=1)]
    resource_type: Literal["image", "raw"]
    format: DocumentFormat
    pages: Annotated[int, Field(ge=1, le=100)] = 1
    bytes: Annotated[int, Field(ge=1, le=15 * 1024 * 1024)]
    original_filename: Annotated[str, Field(min_length=1, max_length=300)]


class ExperienceDocumentPublic(CamelModel):
    id: str
    label: str
    format: str
    pages: int


class ExperienceRoleIn(CamelModel):
    """One position at a company. A promotion is a new role at the same company."""

    title: Annotated[str, Field(min_length=1, max_length=120)]
    employment_type: EmploymentType = "Full-time"
    start: Month = Field(title="Start month", description="When you started this role.")
    end: Month | None = Field(
        default=None, title="End month", description="Leave empty while you still hold this role."
    )
    summary: Copy = ""
    highlights: Annotated[
        list[Line], Field(max_length=10, description="Shown as a + list under the role.")
    ] = []
    skills: Annotated[
        list[Annotated[str, Field(max_length=40)]],
        Field(max_length=20, json_schema_extra=widget("tags")),
    ] = []

    @field_validator("end")
    @classmethod
    def _not_before_start(cls, end: str | None, info: ValidationInfo) -> str | None:
        start = info.data.get("start")
        if end is not None and isinstance(start, str) and end < start:
            raise ValueError("must not be before the start month")
        return end


class ExperienceIn(CamelModel):
    company: Annotated[str, Field(min_length=1, max_length=120)]
    company_url: ExternalUrl | None = Field(default=None, title="Company website")
    logo: ImageUrl | None = Field(default=None, description="Optional logo, shown small.")
    location: Short = Field(default="", description="e.g. Colombo, Sri Lanka · Hybrid")
    roles: Annotated[
        list[ExperienceRoleIn],
        Field(
            min_length=1,
            max_length=20,
            description=(
                "Every position you held here. They are shown newest first and joined "
                "by a line, so a promotion reads as one path."
            ),
        ),
    ]
    documents: Annotated[
        list[ExperienceDocumentIn],
        Field(
            max_length=20,
            description=(
                "Protected PNG service letters, employment letters and certificates. "
                "Visitors see one labelled view-only button for each document."
            ),
            json_schema_extra=widget("documents"),
        ),
    ] = []
    published: bool = Field(default=True, description="Show on the about page.")

    @model_validator(mode="after")
    def _unique_documents(self) -> Self:
        ids = [document.id for document in self.documents]
        public_ids = [document.public_id for document in self.documents]
        if len(ids) != len(set(ids)) or len(public_ids) != len(set(public_ids)):
            raise ValueError("Each attached document must be unique.")
        return self


class ExperienceOut(ExperienceIn):
    id: int
    created_at: datetime
    updated_at: datetime


class ExperienceRolePublic(CamelModel):
    title: str
    employment_type: str
    start: str
    end: str | None
    summary: str
    highlights: list[str]
    skills: list[str]


class ExperiencePublic(CamelModel):
    id: int
    company: str
    company_url: str | None
    logo: str | None
    location: str
    roles: list[ExperienceRolePublic]
    documents: list[ExperienceDocumentPublic] = []


# --- credentials ----------------------------------------------------------------

CredentialKind = Literal["certificate", "badge"]


class CredentialIncludeIn(CamelModel):
    """A certificate earned on the way to a credential, e.g. one course of the
    learning plan behind an AWS Knowledge badge. Shown as a list inside the
    credential's card, never as a card of its own."""

    title: Annotated[str, Field(min_length=1, max_length=160)] = Field(
        description="e.g. Prompt Engineering with Amazon Q Developer"
    )
    completed_on: Month | None = Field(
        default=None, title="Completed", description="The month it was completed."
    )
    image: ImageUrl | None = Field(
        default=None,
        title="Certificate",
        description="A picture of the certificate (PNG or JPG). Visitors open it from the list.",
    )
    url: ExternalUrl | None = Field(
        default=None,
        title="Verification link",
        description="The issuer's public page for it, if there is one.",
    )


class CredentialIncludePublic(CamelModel):
    title: str
    completed_on: str | None
    image: str | None
    url: str | None


class CredentialIn(CamelModel):
    """A certificate of completion or a digital badge, with where to verify it."""

    kind: CredentialKind = Field(
        default="certificate",
        description=(
            "Certificate: a course or exam certificate (LinkedIn Learning, Coursera). "
            "Badge: a digital badge (AWS and others through Credly)."
        ),
    )
    title: Annotated[str, Field(min_length=1, max_length=160)] = Field(
        description="e.g. AWS Certified Cloud Practitioner"
    )
    issuer: Annotated[str, Field(min_length=1, max_length=120)] = Field(
        description="Who issued it, e.g. Amazon Web Services or LinkedIn Learning."
    )
    issuer_logo: BrandIconUrl | None = Field(
        default=None,
        title="Issuer logo",
        description="Shown beside the issuer. Search theSVG by name, or paste any image URL.",
    )
    image: ImageUrl | None = Field(
        default=None,
        description="The badge artwork or a picture of the certificate. Square images suit badges.",
    )
    issued_on: Month = Field(title="Issued", description="The month it was issued.")
    expires_on: Month | None = Field(
        default=None, title="Expires", description="Leave empty if it does not expire."
    )
    credential_id: Annotated[str, Field(max_length=120)] = Field(
        default="", title="Credential ID", description="As printed on the certificate or badge."
    )
    credential_url: ExternalUrl | None = Field(
        default=None,
        title="Verification link",
        description="The issuer's public page for it, e.g. a Credly or LinkedIn Learning link.",
    )
    skills: Annotated[
        list[Annotated[str, Field(max_length=40)]],
        Field(max_length=20, json_schema_extra=widget("tags")),
    ] = []
    description: Copy = ""
    includes: Annotated[
        list[CredentialIncludeIn],
        Field(
            max_length=40,
            title="Included certificates",
            description=(
                "Certificates earned on the way to this one, such as the courses of a "
                "badge's learning plan. Listed inside its card, in this order."
            ),
        ),
    ] = []
    published: bool = Field(default=True, description="Show on /credentials.")

    @field_validator("expires_on")
    @classmethod
    def _not_before_issue(cls, expires: str | None, info: ValidationInfo) -> str | None:
        issued = info.data.get("issued_on")
        if expires is not None and isinstance(issued, str) and expires < issued:
            raise ValueError("must not be before the month it was issued")
        return expires


class CredentialOut(CredentialIn):
    id: int
    created_at: datetime
    updated_at: datetime


class CredentialPublic(CamelModel):
    id: int
    kind: str
    title: str
    issuer: str
    issuer_logo: str | None
    image: str | None
    issued_on: str
    expires_on: str | None
    credential_id: str
    credential_url: str | None
    skills: list[str]
    description: str
    includes: list[CredentialIncludePublic] = []


class ExperienceDocumentSignature(CamelModel):
    cloud_name: str
    api_key: str
    timestamp: int
    folder: str
    signature: str
    upload_url: str
    delivery_type: Literal["authenticated"]


class ExperienceDocumentRegister(CamelModel):
    """Authenticated Cloudinary upload response forwarded by the admin browser."""

    public_id: Annotated[str, Field(max_length=300)]
    version: Annotated[int, Field(ge=1)]
    signature: Annotated[str, Field(max_length=128)]
    resource_type: Literal["image", "raw"]
    delivery_type: Literal["authenticated"]
    format: DocumentFormat
    secure_url: Annotated[str, Field(max_length=1000)]
    pages: Annotated[int, Field(ge=1, le=100)] = 1
    bytes: Annotated[int, Field(ge=1, le=15 * 1024 * 1024)]
    original_filename: Annotated[str, Field(min_length=1, max_length=300)]


# --- media --------------------------------------------------------------------


class MediaSignature(CamelModel):
    cloud_name: str
    api_key: str
    timestamp: int
    folder: str
    signature: str
    upload_url: str
    # Signed: the browser must send it with the upload when present.
    allowed_formats: str | None = None


class MediaSignIn(CamelModel):
    """Optional path below the configured Cloudinary root folder."""

    folder: Annotated[str | None, Field(max_length=120)] = None
    # A media requirements key; it decides the folder and the allowed formats.
    spec: Annotated[str | None, Field(max_length=60)] = None


class MediaRegister(CamelModel):
    """The Cloudinary upload response, forwarded by the browser after a direct upload."""

    public_id: Annotated[str, Field(max_length=300)]
    version: int
    signature: Annotated[str, Field(max_length=128)]
    resource_type: Literal["image", "video"]
    format: Annotated[str, Field(max_length=20)] = ""
    secure_url: Annotated[str, Field(max_length=1000)]
    width: int | None = None
    height: int | None = None
    bytes: int = 0
    duration: float | None = None
    original_filename: Annotated[str, Field(max_length=300)] = ""
    alt: Line = ""
    # The media requirements key the upload is for, if it fills a particular slot.
    spec: Annotated[str | None, Field(max_length=60)] = None


class MediaUpdate(CamelModel):
    alt: Line


class MediaOut(CamelModel):
    id: int
    public_id: str
    kind: Literal["image", "video"]
    url: str
    poster: str | None
    format: str
    width: int | None
    height: int | None
    bytes: int
    duration: float | None
    alt: str
    original_filename: str
    created_at: datetime
    # Advice from the requirements check, filled in right after an upload.
    warnings: list[str] = []


class MediaOrganizeOut(CamelModel):
    moved: int
    skipped: int
    shared: int
    failed: list[str]


# --- shared admin responses ---------------------------------------------------


class ReorderIn(CamelModel):
    ids: Annotated[list[int], Field(max_length=500)]


class AuditOut(CamelModel):
    id: int
    at: datetime
    actor: str
    action: str
    target: str
    ip: str


class SectionSummary(CamelModel):
    key: str
    title: str
    group: str
    description: str
    updated_at: datetime | None
    has_draft: bool = False


class SectionDetail(SectionSummary):
    data: dict[str, object]
    schema_: dict[str, object] = Field(alias="schema")
    # Unpublished changes, if any. `data` is always what visitors see.
    draft: dict[str, object] | None = None
    draft_updated_at: datetime | None = None


class RevisionOut(CamelModel):
    id: int
    created_at: datetime
    actor: str
    data: dict[str, object]


class ContentState(CamelModel):
    """One item of a collection with its live content and any waiting draft."""

    kind: str
    id: int
    # None for kinds without a published switch (skills).
    published: bool | None
    updated_at: datetime
    live: dict[str, object]
    draft: dict[str, object] | None = None
    draft_updated_at: datetime | None = None
    draft_actor: str = ""


class ContentDraftSummary(CamelModel):
    kind: str
    id: int
    updated_at: datetime


class MediaUsage(CamelModel):
    where: str
    label: str
    # published: live now; draft: awaiting publish; history: only an old version.
    state: Literal["published", "draft", "history"] = "published"
    # new: the redesigned site's v2 sections; classic: the old site's sections;
    # both: projects, articles, experience and skills, which both sites show.
    site: Literal["new", "classic", "both"] = "both"


class MediaReplaceIn(CamelModel):
    replacement_id: int


class MediaReplaceOut(CamelModel):
    # Where the old file was in use and now shows the new one.
    replaced: list[MediaUsage]
