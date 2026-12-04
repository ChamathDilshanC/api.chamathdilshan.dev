<!--
@file DATABASE.md
@description Schema changes, migrations and the production runbook.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# Database

## Migrations added (all additive)

| Revision | Change |
|---|---|
| `0006` | Tables `section_drafts`, `section_revisions` |
| `0007` | Table `analytics_events` |
| `0008` | Columns `projects.archived` (default false), `posts.tags` (default `[]`) |
| `0009` | Tables `content_drafts`, `content_revisions` |
| `0010` | Column `posts.body` (JSON, nullable) |

Verified locally on SQLite: `upgrade head`, `alembic check` (no drift), downgrade and
upgrade again. **Not yet run on PostgreSQL.**

## Production runbook (needs explicit approval)

1. Take a Supabase backup or `pg_dump` and confirm it restores into a scratch project.
2. Run `alembic upgrade head` against a staging copy; run `alembic check`.
3. Run it against production, before deploying the new API code.
4. Verify `GET /health` and the admin overview.

Rollback: the previous API ignores the new tables and columns, so redeploy it and leave
the schema. `alembic downgrade 0005_ai_provider_metadata` drops drafts, history, analytics,
tags, archive flags and collection drafts; use it only if that data may be lost.
While the previous API is running, documents kept only for history stay in private storage.

## Content migration

New-site sections use `v2.*` keys, so production sections are untouched. Defaults are
served until a section is first published. `python -m app.seed --sections` writes them
into the database if wanted.
