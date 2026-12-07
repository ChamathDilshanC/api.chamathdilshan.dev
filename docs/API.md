<!--
@file API.md
@description Endpoints added or changed by the portfolio v2 work.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-08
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

`v2.interface` holds the words built into the page layouts (labels, headings, buttons,
the contact form and the 404 page). It needs no migration: until it is saved, the API
serves the defaults from `app/seed/v2.json`. Labels cannot be saved empty.

## Preview

| Method and path | Does |
|---|---|
| `POST /api/admin/preview-token` | Signed pass, 30 minutes, tied to the session |
| `GET /api/preview/content` | Sections with drafts applied |
| `GET /api/preview/projects` | Projects including drafts, excluding archived |
| `GET /api/preview/posts` | Articles including drafts |
| `GET /api/preview/experience` | Experience with drafts applied |
| `GET /api/preview/skills` | Skills with drafts applied |
| `GET /api/preview/credentials` | Credentials with drafts applied, hidden ones included |

Preview routes need header `X-Preview-Token` and are never cached.

## Media

| Method and path | Does |
|---|---|
| `GET /api/admin/media/specs` | Requirements registry |
| `POST /api/admin/media/sign` `{folder?, spec?}` | Signature; send `allowed_formats` to Cloudinary when returned |
| `POST /api/admin/media` `{..., spec?}` | Verify with Cloudinary and record; 422 `{message, errors}`; success may carry `warnings` |
| `POST /api/admin/media/{id}/replace` `{replacementId}` | Repoint live content and drafts; deletes nothing |
| `GET /api/admin/media/inventory` | Account listing (public and protected files) with references, site and recovery totals |
| `POST /api/admin/media/cleanup/plan` | Dry run |
| `POST /api/admin/media/cleanup/execute` | Guarded deletion; see `CLOUDINARY.md` |

## System and caches

| Method and path | Does |
|---|---|
| `GET /api/admin/system` | Live checks. "Page revalidation" sends the site a no-op request with the shared secret: `ok`, or `error` naming HTTP 403 when `CACHE_REVALIDATE_SECRET` differs between the two projects |
| `POST /api/admin/system/cache/refresh` | Drops every public entry in Redis (`content`, `projects`, `blog`, `skills`, `experience`, `credentials`) and revalidates the site, then audit-logs `cache.refresh`. For content changed outside the admin (scripts, restored backups, SQL). Returns `{redis, site}` as `ok`, `error` or `skipped`; a Preview deployment never touches production |

Skill names are unique ignoring case and surrounding whitespace: `POST`/`PUT /api/admin/skills`
and publishing a skill draft answer 409 `A skill named "…" already exists.` A unique index on
`lower(name)` (migration 0012) backs this up for races and direct writes.

Every admin create, update, delete and publish already flushes its own tags after the
commit: Redis first, then the site's `/api/revalidate`. A refused or failed revalidation is
logged and never fails the save.

## Credentials

Certificates (LinkedIn Learning, Coursera, …) and digital badges (AWS through Credly, …)
for the site's `/credentials` page. Migration 0013 adds the `credentials` table.

| Method and path | Does |
|---|---|
| `GET /api/credentials` | Published credentials, newest issue first (then newest added). Cached under `credentials` |
| `GET /api/admin/credentials` | Every credential, hidden ones included, same order |
| `GET /api/admin/credentials/{id}` | One credential |
| `POST /api/admin/credentials` | Create; audit-logs `credential.create` |
| `PUT /api/admin/credentials/{id}` | Save live (keeps history; carries changed fields into a waiting draft) |
| `DELETE /api/admin/credentials/{id}` | Delete with its draft and history |
| `GET /api/admin/schemas/credential` | Editor schema |

`issuedOn` and `expiresOn` are `YYYY-MM`; `expiresOn` may not be before `issuedOn`. An
expired credential stays listed: the site marks it, the owner decides when to hide it.
`credentialUrl` must be an `http(s)` link and `image`/`issuerLogo` an `https` URL or a
site path. Skills are trimmed and de-duplicated ignoring case. Every write flushes the
`credentials` tag and the `/credentials` and `/llms.txt` pages. The page copy (heading,
kicker, statement, search text) is the `v2.page.credentials` section; until it is saved
the API serves its defaults from `app/seed/v2.json`. The editorial chat assistant's
context lists published credentials.

## Drafts for projects, articles, experience, skills and credentials

`{kind}` is `project`, `post`, `experience`, `skill` or `credential`.

| Method and path | Does |
|---|---|
| `GET /api/admin/content-drafts` | Every pending draft: kind, id, time |
| `GET /api/admin/content/{kind}/{id}` | Published version, live data, pending draft and timestamps |
| `PUT /api/admin/content/{kind}/{id}/draft` | Save a draft; the website does not change |
| `DELETE /api/admin/content/{kind}/{id}/draft` | Discard the draft |
| `POST /api/admin/content/{kind}/{id}/publish` | Publish the draft, or a hidden item as saved (409 if nothing new, 422 if incomplete) |
| `POST /api/admin/content/{kind}/{id}/unpublish` | Hide it, keeping draft and history (409 for skills) |
| `GET /api/admin/content/{kind}/{id}/revisions` | Published versions, newest first (30 kept) |
| `POST /api/admin/content/{kind}/{id}/revisions/{revisionId}/restore` | Copy a version into the draft |

The original `PUT` routes still publish immediately. They record history, and the fields
they change are merged into a pending draft so publishing it later does not undo them.
Media alt text and list order are not versioned.

## Public routes changed

| Method and path | Change |
|---|---|
| `GET /api/experience/{id}/documents/{documentId}` | Streams the image (no redirect, so the storage URL is never revealed) |
| `POST /api/chat` | Accepts `site: "classic" \| "editorial"`; 404 when the assistant is turned off. Deploy before the new frontend |

## Content collections

- Projects gain `archived` (archiving unpublishes).
- Posts gain `tags` (at most 12), also in the public shape.
- Posts gain `body`: the editor's JSON document (never HTML), or null. Only listed blocks,
  marks and attributes are stored; addresses are checked; at most 5000 nodes and 200,000
  characters. While present, the new site renders it instead of `sections`, which are kept.
  The current production frontend renders `sections` only.

## Operations and analytics

| Method and path | Does |
|---|---|
| `GET /api/admin/system` | Health: `ok`, `error`, `unverified`, `not_configured` |
| `GET /api/admin/analytics?start&end&compare` | Report for 1 to 366 days; `compare` adds `previous` totals and `previousSeries` |
| `GET /api/admin/overview` | Adds `mediaBytes`, `experience`, `credentials`, `credentialsPublished`, `drafts` |
| `POST /api/analytics/collect` | Public event collector; always 204 once accepted |
