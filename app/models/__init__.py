"""SQLAlchemy models. Importing this package registers every table on Base.metadata."""

from app.models.auth import AdminSession, AuditLog, LoginChallenge
from app.models.content import (
    AnalyticsEvent,
    ContentDraft,
    ContentRevision,
    Credential,
    Experience,
    Media,
    Post,
    Project,
    ProjectRepository,
    ProjectStudioDraft,
    Section,
    SectionDraft,
    SectionRevision,
    Skill,
)

__all__ = [
    "AdminSession",
    "AnalyticsEvent",
    "AuditLog",
    "ContentDraft",
    "ContentRevision",
    "Credential",
    "Experience",
    "LoginChallenge",
    "Media",
    "Post",
    "Project",
    "ProjectRepository",
    "ProjectStudioDraft",
    "Section",
    "SectionDraft",
    "SectionRevision",
    "Skill",
]
