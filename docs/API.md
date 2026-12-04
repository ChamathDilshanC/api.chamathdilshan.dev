<!--
@file API.md
@description Endpoints added or changed by the portfolio v2 work.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# API changes

All `/api/admin/*` routes require the owner session; writes also require an allowed `Origin`.
Existing routes keep their behaviour. New response fields are additions.

## Sections (`v2.*` keys drive the new site)

| Method and path | Does |
|---|---|
| `PUT /api/admin/sections/{key}` | Validate and publish immediately (unchanged) |
| `PUT` / `DELETE /api/admin/sections/{key}/draft` | Save or discard a draft |
| `POST /api/admin/sections/{key}/publish` | Publish the draft (409 if none) |
| `GET /api/admin/sections/{key}/revisions` | Published versions, newest first (30 kept) |
| `POST /api/admin/sections/{key}/revisions/{id}/restore` | Copy a version into the draft |

## Preview

| Method and path | Does |
|---|---|
| `POST /api/admin/preview-token` | Signed pass, 30 minutes, tied to the session |
| `GET /api/preview/content` | Sections with drafts applied |
| `GET /api/preview/projects` | Projects including drafts, excluding archived |
| `GET /api/preview/posts` | Articles including drafts |

Preview routes need header `X-Preview-Token` and are never cached.

## Media

| Method and path | Does |
|---|---|
| `GET /api/admin/media/specs` | Requirements registry |
| `POST /api/admin/media/sign` `{folder?, spec?}` | Signature; send `allowed_formats` to Cloudinary when returned |
| `POST /api/admin/media` `{..., spec?}` | Verify with Cloudinary and record; 422 `{message, errors}`; success may carry `warnings` |
| `POST /api/admin/media/{id}/replace` `{replacementId}` | Repoint live content and drafts; deletes nothing |
| `GET /api/admin/media/inventory` | Account listing with references |
| `POST /api/admin/media/cleanup/plan` | Dry run |
| `POST /api/admin/media/cleanup/execute` | Guarded deletion; see `CLOUDINARY.md` |

## Content collections

- Projects gain `archived` (archiving unpublishes).
- Posts gain `tags` (at most 12), also in the public shape.

## Operations and analytics

| Method and path | Does |
|---|---|
| `GET /api/admin/system` | Health: `ok`, `error`, `unverified`, `not_configured` |
| `GET /api/admin/analytics?start&end&compare` | Report for 1 to 366 days |
| `GET /api/admin/overview` | Adds `mediaBytes`, `experience`, `drafts` |
| `POST /api/analytics/collect` | Public event collector; always 204 once accepted |
