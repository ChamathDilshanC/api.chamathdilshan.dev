"""Owner-only content management. Every route requires a live admin session and,
for writes, a trusted Origin (SECURITY.md §8, §18). Nothing here is cacheable."""

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import settings
from app.core.http_cache import no_store
from app.integrations.cloudinary import CloudinaryError
from app.integrations.github import GitHubError
from app.media_specs import MEDIA_SPECS, MediaSpecOut, spec_out
from app.models import (
    ContentDraft,
    Credential,
    Experience,
    Media,
    Post,
    Project,
    ProjectStudioDraft,
    SectionDraft,
    Skill,
)
from app.schemas.analytics import AnalyticsOut
from app.schemas.common import CamelModel
from app.schemas.entities import (
    AuditOut,
    ContentDraftSummary,
    ContentState,
    CredentialIn,
    CredentialOut,
    ExperienceDocumentIn,
    ExperienceDocumentRegister,
    ExperienceDocumentSignature,
    ExperienceIn,
    ExperienceOut,
    MediaOrganizeOut,
    MediaOut,
    MediaRegister,
    MediaReplaceIn,
    MediaReplaceOut,
    MediaSignature,
    MediaSignIn,
    MediaUpdate,
    PostIn,
    PostOut,
    ProjectIn,
    ProjectOut,
    ReorderIn,
    RevisionOut,
    SectionDetail,
    SectionSummary,
    SkillIn,
    SkillOut,
)
from app.schemas.operations import (
    CacheRefreshOut,
    CleanupExecuteIn,
    CleanupExecuteOut,
    CleanupPlanIn,
    CleanupPlanOut,
    InventoryOut,
    SystemOut,
)
from app.schemas.studio import (
    AnalyzeRepositoryIn,
    CreateProjectFromDraftIn,
    GenerateDraftIn,
    RepositoryPage,
    StudioDraftOut,
    UpdateDraftIn,
)
from app.security import preview
from app.security.deps import DB, CurrentAdmin, require_admin, require_trusted_origin
from app.security.preview import PreviewToken
from app.services import (
    analytics,
    audit,
    credentials,
    documents,
    experience,
    media,
    media_cleanup,
    posts,
    projects,
    sections,
    skills,
    studio,
    system,
    versions,
)
from app.services.article_import import ArticleImportIn, ArticleImportOut, import_article


def _private(response: Response) -> None:
    no_store(response)


router = APIRouter(
    dependencies=[
        Depends(require_admin),
        Depends(require_trusted_origin),
        Depends(_private),
    ]
)

SCHEMAS: dict[str, type[CamelModel]] = {
    "project": ProjectIn,
    "post": PostIn,
    "skill": SkillIn,
    "experience": ExperienceIn,
    "credential": CredentialIn,
}


@router.post("/posts/import-preview", response_model=ArticleImportOut)
async def preview_article_import(data: ArticleImportIn) -> ArticleImportOut:
    """Validate HTML and return editable draft data without saving a record."""
    try:
        return import_article(data.html)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- overview -----------------------------------------------------------------


@router.get("/overview")
async def overview(db: DB) -> dict[str, Any]:
    async def count(model: Any, *where: Any) -> int:
        return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    logs = await audit.recent(db, 12)
    return {
        "projects": await count(Project),
        "projectsPublished": await count(Project, Project.published.is_(True)),
        "posts": await count(Post),
        "postsPublished": await count(Post, Post.published.is_(True)),
        "skills": await count(Skill),
        "media": await count(Media),
        "mediaBytes": int(await db.scalar(select(func.coalesce(func.sum(Media.bytes), 0))) or 0),
        "experience": await count(Experience),
        "credentials": await count(Credential),
        "credentialsPublished": await count(Credential, Credential.published.is_(True)),
        "drafts": await count(SectionDraft) + await count(ContentDraft),
        "mediaConfigured": settings.cloudinary_configured,
        "recent": [
            AuditOut.model_validate(r, from_attributes=True).model_dump(by_alias=True, mode="json")
            for r in logs
        ],
    }


@router.get("/analytics", response_model=AnalyticsOut)
async def analytics_report(start: date, end: date, db: DB, compare: bool = False) -> Any:
    """Aggregated visitor numbers for an inclusive range of at most 366 days."""
    if end < start or (end - start).days > 365:
        raise HTTPException(422, detail="Choose a range of 1 to 366 days.")
    return await analytics.report(db, start, end, compare=compare)


@router.get("/audit-logs", response_model=list[AuditOut])
async def audit_logs(db: DB, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> Any:
    return [AuditOut.model_validate(r, from_attributes=True) for r in await audit.recent(db, limit)]


@router.get("/schemas/{name}")
async def schema(
    name: Literal["project", "post", "skill", "experience", "credential"],
) -> dict[str, Any]:
    """JSON Schema the admin renders its editors from."""
    result: dict[str, Any] = SCHEMAS[name].model_json_schema(by_alias=True)
    return result


# --- GitHub AI Project Studio -----------------------------------------------


def _studio_error(exc: GitHubError) -> HTTPException:
    code = exc.status or 502
    if code == 429:
        code = status.HTTP_429_TOO_MANY_REQUESTS
    if code not in {404, 409, 422, 428, 429, 502, 503, 504}:
        code = status.HTTP_502_BAD_GATEWAY
    return HTTPException(
        code,
        detail={
            "code": exc.code or "studio_error",
            "message": str(exc),
        },
        headers={"Retry-After": exc.retry_after} if exc.retry_after else None,
    )


@router.get("/github/repositories", response_model=RepositoryPage)
async def github_repositories(
    db: DB,
    page: Annotated[int, Query(ge=1, le=100)] = 1,
    per_page: Annotated[int, Query(ge=1, le=50)] = 20,
    search: Annotated[str, Query(max_length=100)] = "",
    sort: Annotated[str, Query(max_length=20)] = "updated",
    visibility: Annotated[str, Query(pattern="^(all|public|private)$")] = "all",
    include_forks: Annotated[bool, Query()] = True,
    include_archived: Annotated[bool, Query()] = True,
) -> RepositoryPage:
    try:
        return await studio.list_repositories(
            db,
            page,
            per_page,
            search,
            sort,
            visibility,
            include_forks,
            include_archived,
        )
    except GitHubError as exc:
        raise _studio_error(exc) from exc


@router.post("/github/analyze", response_model=StudioDraftOut, status_code=status.HTTP_201_CREATED)
async def analyze_github_repository(
    data: AnalyzeRepositoryIn, admin: CurrentAdmin, db: DB
) -> StudioDraftOut:
    try:
        row = await studio.analyze(db, data)
    except GitHubError as exc:
        raise _studio_error(exc) from exc
    await audit.record(
        db, "project-studio.analyze", actor=admin.email, target=row.repository_url, ip=admin.ip
    )
    return studio.draft_out(row)


@router.get("/studio/drafts/{draft_id}", response_model=StudioDraftOut)
async def get_studio_draft(draft_id: str, db: DB) -> StudioDraftOut:
    row = await db.get(ProjectStudioDraft, draft_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Studio draft not found.")
    return studio.draft_out(row)


@router.post("/studio/drafts/{draft_id}/generate", response_model=StudioDraftOut)
async def generate_studio_draft(
    draft_id: str, data: GenerateDraftIn, admin: CurrentAdmin, db: DB
) -> StudioDraftOut:
    if data.draft_id != draft_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Draft id does not match the request path."
        )
    try:
        row = await studio.generate(db, data)
    except GitHubError as exc:
        raise _studio_error(exc) from exc
    await audit.record(
        db, "project-studio.generate", actor=admin.email, target=draft_id, ip=admin.ip
    )
    return studio.draft_out(row)


@router.put("/studio/drafts/{draft_id}", response_model=StudioDraftOut)
async def update_studio_draft(
    draft_id: str, data: UpdateDraftIn, admin: CurrentAdmin, db: DB
) -> StudioDraftOut:
    try:
        row = await studio.update_draft(db, draft_id, data)
    except GitHubError as exc:
        raise _studio_error(exc) from exc
    await audit.record(db, "project-studio.review", actor=admin.email, target=draft_id, ip=admin.ip)
    return studio.draft_out(row)


@router.post("/studio/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project_from_studio(
    data: CreateProjectFromDraftIn, admin: CurrentAdmin, db: DB
) -> ProjectOut:
    try:
        row = await studio.create_project(db, data)
    except GitHubError as exc:
        raise _studio_error(exc) from exc
    await versions.created(db, "project", row.id, admin.email)
    await audit.record(db, "project-studio.create", actor=admin.email, target=row.slug, ip=admin.ip)
    return projects.to_out(row)


# --- sections -----------------------------------------------------------------


@router.get("/sections", response_model=list[SectionSummary])
async def list_sections(db: DB) -> Any:
    return await sections.list_sections(db)


@router.get("/sections/{key}", response_model=SectionDetail)
async def get_section(key: str, db: DB) -> Any:
    return await sections.get_section(db, key)


@router.put("/sections/{key}", response_model=SectionDetail)
async def save_section(
    key: str, admin: CurrentAdmin, db: DB, data: Annotated[dict[str, Any], Body()]
) -> Any:
    try:
        result = await sections.save_section(db, key, data, actor=admin.email)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(db, "section.update", actor=admin.email, target=key, ip=admin.ip)
    return result


def _invalid(exc: ValidationError) -> HTTPException:
    return HTTPException(
        422,
        detail=exc.errors(include_url=False, include_context=False, include_input=False),
    )


@router.put("/sections/{key}/draft", response_model=SectionDetail)
async def save_section_draft(
    key: str, admin: CurrentAdmin, db: DB, data: Annotated[dict[str, Any], Body()]
) -> Any:
    try:
        result = await sections.save_draft(db, key, data)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(db, "section.draft", actor=admin.email, target=key, ip=admin.ip)
    return result


@router.delete("/sections/{key}/draft", response_model=SectionDetail)
async def discard_section_draft(key: str, admin: CurrentAdmin, db: DB) -> Any:
    result = await sections.discard_draft(db, key)
    await audit.record(db, "section.draft-discard", actor=admin.email, target=key, ip=admin.ip)
    return result


@router.post("/sections/{key}/publish", response_model=SectionDetail)
async def publish_section(key: str, admin: CurrentAdmin, db: DB) -> Any:
    try:
        result = await sections.publish_draft(db, key, admin.email)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(db, "section.publish", actor=admin.email, target=key, ip=admin.ip)
    return result


@router.get("/sections/{key}/revisions", response_model=list[RevisionOut])
async def section_revisions(key: str, db: DB) -> Any:
    return await sections.revisions(db, key)


@router.post("/sections/{key}/revisions/{revision_id}/restore", response_model=SectionDetail)
async def restore_section_revision(
    key: str, revision_id: int, admin: CurrentAdmin, db: DB
) -> Any:
    try:
        result = await sections.restore_revision(db, key, revision_id)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(
        db, "section.restore", actor=admin.email, target=f"{key}#{revision_id}", ip=admin.ip
    )
    return result


@router.post("/preview-token", response_model=PreviewToken)
async def preview_token(admin: CurrentAdmin) -> PreviewToken:
    """A short-lived pass that lets the site render drafts for this session only."""
    return preview.issue(admin.session)


# --- projects -----------------------------------------------------------------


@router.get("/projects", response_model=list[ProjectOut])
async def list_projects(db: DB) -> Any:
    return await projects.list_admin(db)


@router.get("/projects/{project_id}", response_model=ProjectOut)
async def get_project(project_id: int, db: DB) -> Any:
    return projects.to_out(await projects.get(db, project_id))


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(data: ProjectIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await projects.create(db, data)
    await versions.created(db, "project", result.id, admin.email)
    await audit.record(db, "project.create", actor=admin.email, target=result.slug, ip=admin.ip)
    return result


@router.put("/projects/{project_id}", response_model=ProjectOut)
async def update_project(project_id: int, data: ProjectIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await versions.save_live(
        db, "project", project_id, lambda: projects.update(db, project_id, data), admin.email
    )
    await audit.record(db, "project.update", actor=admin.email, target=result.slug, ip=admin.ip)
    return result


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: int, admin: CurrentAdmin, db: DB) -> None:
    slug = await projects.delete(db, project_id)
    await audit.record(db, "project.delete", actor=admin.email, target=slug, ip=admin.ip)


@router.post("/projects/reorder", response_model=list[ProjectOut])
async def reorder_projects(data: ReorderIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await projects.reorder(db, data.ids)
    await audit.record(db, "project.reorder", actor=admin.email, ip=admin.ip)
    return result


# --- journal posts ------------------------------------------------------------


@router.get("/posts", response_model=list[PostOut])
async def list_posts(db: DB) -> Any:
    return await posts.list_admin(db)


@router.get("/posts/{post_id}", response_model=PostOut)
async def get_post(post_id: int, db: DB) -> Any:
    return posts.to_out(await posts.get(db, post_id))


@router.post("/posts", response_model=PostOut, status_code=status.HTTP_201_CREATED)
async def create_post(data: PostIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await posts.create(db, data)
    await versions.created(db, "post", result.id, admin.email)
    await audit.record(db, "post.create", actor=admin.email, target=result.slug, ip=admin.ip)
    return result


@router.put("/posts/{post_id}", response_model=PostOut)
async def update_post(post_id: int, data: PostIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await versions.save_live(
        db, "post", post_id, lambda: posts.update(db, post_id, data), admin.email
    )
    await audit.record(db, "post.update", actor=admin.email, target=result.slug, ip=admin.ip)
    return result


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(post_id: int, admin: CurrentAdmin, db: DB) -> None:
    slug = await posts.delete(db, post_id)
    await audit.record(db, "post.delete", actor=admin.email, target=slug, ip=admin.ip)


# --- work experience ----------------------------------------------------------


@router.post("/experience-documents/sign", response_model=ExperienceDocumentSignature)
async def sign_experience_document(data: MediaSignIn | None = None) -> Any:
    """Short-lived signature for an authenticated document upload."""
    try:
        return documents.signature(data.folder if data else None)
    except CloudinaryError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post("/experience-documents", response_model=ExperienceDocumentIn)
async def register_experience_document(data: ExperienceDocumentRegister) -> Any:
    """Verify Cloudinary's response before a reference can be saved on experience."""
    try:
        return documents.register(data)
    except CloudinaryError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/experience", response_model=list[ExperienceOut])
async def list_experience(db: DB) -> Any:
    return await experience.list_admin(db)


@router.get("/experience/{experience_id}", response_model=ExperienceOut)
async def get_experience(experience_id: int, db: DB) -> Any:
    return experience.to_out(await experience.get(db, experience_id))


@router.post("/experience", response_model=ExperienceOut, status_code=status.HTTP_201_CREATED)
async def create_experience(data: ExperienceIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await experience.create(db, data)
    await versions.created(db, "experience", result.id, admin.email)
    await audit.record(
        db, "experience.create", actor=admin.email, target=result.company, ip=admin.ip
    )
    return result


@router.put("/experience/{experience_id}", response_model=ExperienceOut)
async def update_experience(
    experience_id: int, data: ExperienceIn, admin: CurrentAdmin, db: DB
) -> Any:
    result = await versions.save_live(
        db,
        "experience",
        experience_id,
        lambda: experience.update(db, experience_id, data),
        admin.email,
    )
    await audit.record(
        db, "experience.update", actor=admin.email, target=result.company, ip=admin.ip
    )
    return result


@router.delete("/experience/{experience_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_experience(experience_id: int, admin: CurrentAdmin, db: DB) -> None:
    company = await experience.delete(db, experience_id)
    await audit.record(db, "experience.delete", actor=admin.email, target=company, ip=admin.ip)


# --- skills -------------------------------------------------------------------


@router.get("/skills", response_model=list[SkillOut])
async def list_skills(db: DB) -> Any:
    return await skills.list_admin(db)


@router.post("/skills", response_model=SkillOut, status_code=status.HTTP_201_CREATED)
async def create_skill(data: SkillIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await skills.create(db, data)
    await versions.created(db, "skill", result.id, admin.email)
    await audit.record(db, "skill.create", actor=admin.email, target=result.name, ip=admin.ip)
    return result


@router.put("/skills/{skill_id}", response_model=SkillOut)
async def update_skill(skill_id: int, data: SkillIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await versions.save_live(
        db, "skill", skill_id, lambda: skills.update(db, skill_id, data), admin.email
    )
    await audit.record(db, "skill.update", actor=admin.email, target=result.name, ip=admin.ip)
    return result


@router.delete("/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skill(skill_id: int, admin: CurrentAdmin, db: DB) -> None:
    name = await skills.delete(db, skill_id)
    await audit.record(db, "skill.delete", actor=admin.email, target=name, ip=admin.ip)


@router.post("/skills/reorder", response_model=list[SkillOut])
async def reorder_skills(data: ReorderIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await skills.reorder(db, data.ids)
    await audit.record(db, "skill.reorder", actor=admin.email, ip=admin.ip)
    return result


# --- credentials -----------------------------------------------------------------


@router.get("/credentials", response_model=list[CredentialOut])
async def list_credentials(db: DB) -> Any:
    return await credentials.list_admin(db)


@router.get("/credentials/{credential_id}", response_model=CredentialOut)
async def get_credential(credential_id: int, db: DB) -> Any:
    return credentials.to_out(await credentials.get(db, credential_id))


@router.post("/credentials", response_model=CredentialOut, status_code=status.HTTP_201_CREATED)
async def create_credential(data: CredentialIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await credentials.create(db, data)
    await versions.created(db, "credential", result.id, admin.email)
    await audit.record(
        db, "credential.create", actor=admin.email, target=result.title, ip=admin.ip
    )
    return result


@router.put("/credentials/{credential_id}", response_model=CredentialOut)
async def update_credential(
    credential_id: int, data: CredentialIn, admin: CurrentAdmin, db: DB
) -> Any:
    result = await versions.save_live(
        db,
        "credential",
        credential_id,
        lambda: credentials.update(db, credential_id, data),
        admin.email,
    )
    await audit.record(
        db, "credential.update", actor=admin.email, target=result.title, ip=admin.ip
    )
    return result


@router.delete("/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential(credential_id: int, admin: CurrentAdmin, db: DB) -> None:
    title = await credentials.delete(db, credential_id)
    await audit.record(db, "credential.delete", actor=admin.email, target=title, ip=admin.ip)


# --- drafts and versions of collection items -----------------------------------


@router.get("/content-drafts", response_model=list[ContentDraftSummary])
async def list_content_drafts(db: DB) -> Any:
    return await versions.pending(db)


@router.get("/content/{kind}/{item_id}", response_model=ContentState)
async def get_content_state(kind: versions.KindName, item_id: int, db: DB) -> Any:
    return await versions.state(db, kind, item_id)


@router.put("/content/{kind}/{item_id}/draft", response_model=ContentState)
async def save_content_draft(
    kind: versions.KindName,
    item_id: int,
    admin: CurrentAdmin,
    db: DB,
    data: Annotated[dict[str, Any], Body()],
) -> Any:
    try:
        result = await versions.save_draft(db, kind, item_id, data, admin.email)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(db, f"{kind}.draft", actor=admin.email, target=str(item_id), ip=admin.ip)
    return result


@router.delete("/content/{kind}/{item_id}/draft", response_model=ContentState)
async def discard_content_draft(
    kind: versions.KindName, item_id: int, admin: CurrentAdmin, db: DB
) -> Any:
    result = await versions.discard(db, kind, item_id)
    await audit.record(
        db, f"{kind}.draft-discard", actor=admin.email, target=str(item_id), ip=admin.ip
    )
    return result


@router.post("/content/{kind}/{item_id}/publish", response_model=ContentState)
async def publish_content(
    kind: versions.KindName, item_id: int, admin: CurrentAdmin, db: DB
) -> Any:
    try:
        result = await versions.publish(db, kind, item_id, admin.email)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(db, f"{kind}.publish", actor=admin.email, target=str(item_id), ip=admin.ip)
    return result


@router.post("/content/{kind}/{item_id}/unpublish", response_model=ContentState)
async def unpublish_content(
    kind: versions.KindName, item_id: int, admin: CurrentAdmin, db: DB
) -> Any:
    result = await versions.unpublish(db, kind, item_id)
    await audit.record(
        db, f"{kind}.unpublish", actor=admin.email, target=str(item_id), ip=admin.ip
    )
    return result


@router.get("/content/{kind}/{item_id}/revisions", response_model=list[RevisionOut])
async def list_content_revisions(kind: versions.KindName, item_id: int, db: DB) -> Any:
    return await versions.revisions(db, kind, item_id)


@router.post(
    "/content/{kind}/{item_id}/revisions/{revision_id}/restore", response_model=ContentState
)
async def restore_content_revision(
    kind: versions.KindName, item_id: int, revision_id: int, admin: CurrentAdmin, db: DB
) -> Any:
    try:
        result = await versions.restore(db, kind, item_id, revision_id, admin.email)
    except ValidationError as exc:
        raise _invalid(exc) from exc
    await audit.record(db, f"{kind}.restore", actor=admin.email, target=str(item_id), ip=admin.ip)
    return result


# --- media --------------------------------------------------------------------


@router.post("/media/sign", response_model=MediaSignature)
async def sign_upload(data: MediaSignIn | None = None) -> Any:
    """Short-lived signature for one direct browser → Cloudinary upload."""
    return media.signature(data.folder, data.spec) if data else media.signature()


@router.get("/media/specs", response_model=list[MediaSpecOut])
async def media_requirements() -> Any:
    """The requirements shown beside every upload field."""
    return [spec_out(spec) for spec in MEDIA_SPECS.values()]


@router.post("/media", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
async def register_media(data: MediaRegister, admin: CurrentAdmin, db: DB) -> Any:
    result = await media.register(db, data)
    await audit.record(db, "media.upload", actor=admin.email, target=result.public_id, ip=admin.ip)
    return result


@router.get("/media", response_model=list[MediaOut])
async def list_media(
    db: DB, kind: Annotated[Literal["image", "video"] | None, Query()] = None
) -> Any:
    return await media.list_media(db, kind)


@router.get("/media/inventory", response_model=InventoryOut)
async def media_inventory(db: DB) -> Any:
    return await media_cleanup.inventory(db)


@router.post("/media/cleanup/plan", response_model=CleanupPlanOut)
async def plan_cleanup(data: CleanupPlanIn, db: DB) -> Any:
    """Dry run: nothing is changed."""
    return await media_cleanup.plan(db, data)


@router.post("/media/cleanup/execute", response_model=CleanupExecuteOut)
async def execute_cleanup(data: CleanupExecuteIn, admin: CurrentAdmin, db: DB) -> Any:
    return await media_cleanup.execute(db, data, actor=admin.email, ip=admin.ip)


@router.get("/system", response_model=SystemOut)
async def system_status(db: DB) -> Any:
    return await system.report(db)


@router.post("/system/cache/refresh", response_model=CacheRefreshOut)
async def refresh_caches(admin: CurrentAdmin, db: DB) -> Any:
    """Refresh every public cache (API Redis + site) after an out-of-band change."""
    result = await system.refresh_caches()
    await audit.record(
        db,
        "cache.refresh",
        actor=admin.email,
        target="all content",
        ip=admin.ip,
        detail={"redis": result.redis, "site": result.site},
    )
    return result


@router.post("/media/organize", response_model=MediaOrganizeOut)
async def organize_media(admin: CurrentAdmin, db: DB) -> Any:
    result = await media.organize(db)
    await audit.record(db, "media.organize", actor=admin.email, target="cloudinary", ip=admin.ip)
    return result


@router.patch("/media/{media_id}", response_model=MediaOut)
async def update_media(media_id: int, data: MediaUpdate, db: DB) -> Any:
    return await media.update_alt(db, media_id, data.alt)


@router.get("/media/{media_id}/usages")
async def media_usages(media_id: int, db: DB) -> Any:
    row = await media.get(db, media_id)
    return [u.model_dump(by_alias=True) for u in await media.usages(db, row)]


@router.post("/media/{media_id}/replace", response_model=MediaReplaceOut)
async def replace_media(media_id: int, data: MediaReplaceIn, admin: CurrentAdmin, db: DB) -> Any:
    result = await media.replace(db, media_id, data.replacement_id, actor=admin.email)
    await audit.record(
        db,
        "media.replace",
        actor=admin.email,
        target=f"{media_id}>{data.replacement_id}",
        ip=admin.ip,
        detail={"places": len(result.replaced)},
    )
    return result


@router.delete("/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_media(
    media_id: int, admin: CurrentAdmin, db: DB, force: Annotated[bool, Query()] = False
) -> None:
    row = await media.delete(db, media_id, force=force)
    await audit.record(db, "media.delete", actor=admin.email, target=row.public_id, ip=admin.ip)
