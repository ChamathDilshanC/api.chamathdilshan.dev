"""Content tables: editable site sections, projects, journal posts, skills, work experience,
credentials and media."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, JSONType, UTCDateTime, utcnow


class Section(Base):
    """One editable block of the public site, stored as a validated JSON document.

    The shape of `data` is defined per key in app/schemas/sections.py.
    """

    __tablename__ = "sections"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(80), default="")
    year: Mapped[str] = mapped_column(String(10), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    intro: Mapped[str] = mapped_column(Text, default="")
    discover: Mapped[str] = mapped_column(Text, default="")
    explore: Mapped[str] = mapped_column(Text, default="")
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    # {url, alt} — the card image used in grids and lists.
    thumbnail: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    # {kind: image|video, url, alt, poster} — the case-study hero.
    hero: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    # [{kind, url, alt, poster}, …] — images and videos for the case study.
    gallery: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    tech: Mapped[list[str]] = mapped_column(JSONType, default=list)
    live_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    repo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    template: Mapped[str] = mapped_column(String(40), default="legacy")
    template_config: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    studio_content: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    seo: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    repositories: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    featured: Mapped[bool] = mapped_column(Boolean, default=True)
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Put away: hidden from the public and from the default admin list.
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ProjectStudioDraft(Base):
    """Durable GitHub-to-portfolio workflow state.

    Draft JSON is intentionally separate from the legacy project columns so an
    incomplete import cannot alter an existing published project.
    """

    __tablename__ = "project_studio_drafts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    repository_url: Mapped[str] = mapped_column(String(500), index=True)
    source_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="analyzed", index=True)
    analysis: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    template: Mapped[str] = mapped_column(String(40), default="minimal-case-study")
    media_layout: Mapped[str] = mapped_column(String(40), default="cinematic-hero")
    privacy_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    provider_failures: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    token_usage: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ProjectRepository(Base):
    """A normalized repository association for one portfolio project."""

    __tablename__ = "project_repositories"
    __table_args__ = (
        UniqueConstraint("project_id", "url", name="uq_project_repositories_project_url"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    url: Mapped[str] = mapped_column(String(500))
    owner: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(40), default="other")
    primary: Mapped[bool] = mapped_column(Boolean, default=False)
    visibility: Mapped[str] = mapped_column(String(20), default="public")
    repo_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONType, default=dict)
    submodules: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    source_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(80), default="")
    date: Mapped[date] = mapped_column(Date)
    excerpt: Mapped[str] = mapped_column(Text, default="")
    cover: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    # [{title, paragraphs: [...], images: [{url, alt}]}]
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    # Rich text document; while present it replaces `sections` on the new site.
    body: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSONType, default=list, server_default=text("'[]'"))
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Skill(Base):
    __tablename__ = "skills"
    # One skill per name, ignoring case ("React" and "react" are the same
    # skill). The services check first and answer 409; this index is the
    # guarantee against races and writes that bypass them (migration 0012).
    __table_args__ = (Index("uq_skills_name_lower", func.lower(text("name")), unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(60))
    category: Mapped[str] = mapped_column(String(60), default="")
    icon: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Shown in the scrolling strip on the home page.
    featured: Mapped[bool] = mapped_column(Boolean, default=True)
    # Shown in the Stack grid on the about page.
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Experience(Base):
    """One employer on the about page, with every role held there (LinkedIn style).

    Roles live in a JSON list because they are always read and edited together
    with their company. The public order is derived from the role dates.
    """

    __tablename__ = "experiences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company: Mapped[str] = mapped_column(String(120))
    company_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    location: Mapped[str] = mapped_column(String(120), default="")
    # [{title, employmentType, start: "YYYY-MM", end: "YYYY-MM" | null, summary,
    #   highlights: [...], skills: [...]}, …]
    roles: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    # Protected Cloudinary references. Public responses expose only display metadata;
    # file bytes are delivered through a validated, no-store API endpoint.
    documents: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    published: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Credential(Base):
    """A certificate or digital badge shown on /credentials: a LinkedIn Learning
    certificate of completion, an AWS badge issued through Credly, and so on.

    Order is never stored. The page lists the newest issue first, so a new
    credential lands in the right place without any reordering.
    """

    __tablename__ = "credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # certificate | badge
    kind: Mapped[str] = mapped_column(String(20), default="certificate")
    title: Mapped[str] = mapped_column(String(160))
    issuer: Mapped[str] = mapped_column(String(120))
    # A brand mark for the issuer (theSVG or any image URL).
    issuer_logo: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # The badge artwork or a picture of the certificate.
    image: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # "YYYY-MM"; sorts as text.
    issued_on: Mapped[str] = mapped_column(String(7), index=True)
    expires_on: Mapped[str | None] = mapped_column(String(7), nullable=True)
    credential_id: Mapped[str] = mapped_column(String(120), default="")
    # The issuer's verification page (Credly, LinkedIn Learning, …).
    credential_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    skills: Mapped[list[str]] = mapped_column(JSONType, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    # Certificates earned on the way to this one (CredentialIncludeIn), in order.
    includes: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Media(Base):
    """An asset uploaded to Cloudinary. The file itself lives on Cloudinary's CDN."""

    __tablename__ = "media"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(10))  # image | video
    url: Mapped[str] = mapped_column(String(1000))
    format: Mapped[str] = mapped_column(String(20), default="")
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    alt: Mapped[str] = mapped_column(String(300), default="")
    original_filename: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class SectionDraft(Base):
    """Unpublished changes to one section. Never served by the public API."""

    __tablename__ = "section_drafts"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class SectionRevision(Base):
    """A published version of a section, kept so it can be restored."""

    __tablename__ = "section_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    # Who published it (the signed-in owner's address), as in the audit log.
    actor: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ContentDraft(Base):
    """Unpublished changes to one project, article, company or skill.

    The live row keeps serving visitors until the draft is published.
    """

    __tablename__ = "content_drafts"

    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    item_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    actor: Mapped[str] = mapped_column(String(320), default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ContentRevision(Base):
    """A published version of a project, article, company or skill."""

    __tablename__ = "content_revisions"
    __table_args__ = (Index("ix_content_revisions_item", "kind", "item_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20))
    item_id: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    actor: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AnalyticsEvent(Base):
    """One anonymous visitor event. Holds no address, cookie or personal data."""

    __tablename__ = "analytics_events"
    __table_args__ = (
        Index("ix_analytics_events_day_kind", "day", "kind"),
        Index("ix_analytics_events_visitor_at", "visitor", "at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(12))
    path: Mapped[str] = mapped_column(String(300))
    # Keyed hashes that change daily; they cannot be turned back into a person.
    visitor: Mapped[str] = mapped_column(String(32))
    session: Mapped[str] = mapped_column(String(32))
    referrer: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(60), default="")
    device: Mapped[str] = mapped_column(String(10), default="")
    browser: Mapped[str] = mapped_column(String(30), default="")
    country: Mapped[str] = mapped_column(String(2), default="")
    target: Mapped[str] = mapped_column(String(300), default="")
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
