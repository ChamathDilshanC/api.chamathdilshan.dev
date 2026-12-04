<!--
@file DATABASE.md
@description Schema changes, migrations and the production runbook.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
-->

# Database

## Migrations added

| Revision | Change |
|---|---|
| `0006` | Tables `section_drafts`, `section_revisions` |
| `0007` | Table `analytics_events` |
| `0008` | Columns `projects.archived` (default false), `posts.tags` (default `[]`) |
| `0009` | Tables `content_drafts`, `content_revisions` |
| `0010` | Column `posts.body` (JSON, nullable) |
| `0011` | PostgreSQL only: `project_studio_drafts.provider_failures` from `json` to `jsonb`, values kept |

`0006` to `0010` only add tables and columns. `0011` changes one column's type in place.
Migration `0005` created that column as `json`, while the model and every other JSON
column use `jsonb`, so `alembic check` on PostgreSQL reported drift. The column holds
only the provider errors of Studio drafts.

### Verified on 2026-12-05

- SQLite: `upgrade head`, `alembic check` (no drift), downgrade and upgrade again.
- Local PostgreSQL 18.2, a throwaway cluster
  (`tests/integration/test_postgres_migrations.py`):
  1. Upgrade to `0005` and insert rows shaped like the released site's: old-site
     sections, a published and a hidden project, an article with a video cover and
     section images, an experience entry with a protected document, a skill, a media
     record and a Studio draft with recorded failures.
  2. Upgrade to `head`: every stored value is unchanged, the new defaults are set, and
     `alembic check` finds no drift.
  3. Through the API on PostgreSQL: a draft leaves the live article alone, publishing
     changes only the edited field, and the baseline version restores into a draft.
  4. Downgrade to `0005`: every row is as before, apart from the published edit, and
     the column type is back to `json`.
  5. Upgrade again.
- The full backend suite also passes on that PostgreSQL database
  (`TEST_DATABASE_URL`, 281 tests).

Not verified: a copy of the production database. Nothing has been run against
Supabase.

## Production runbook (needs explicit approval)

1. Take a Supabase backup or `pg_dump` and confirm it restores into a scratch project.
2. Restore that backup into a staging database and run `alembic upgrade head` and
   `alembic check` there. Then run the migration test against a copy, if it is safe to
   reset one.
3. Run it against production, before deploying the new API code.
4. Verify `GET /health` and the admin overview.

Rollback: the previous API ignores the new tables and columns, so redeploy it and leave
the schema. `alembic downgrade 0005_ai_provider_metadata` drops drafts, history, analytics,
tags, archive flags and collection drafts, and returns `provider_failures` to `json`;
use it only if that data may be lost.
While the previous API is running, documents kept only for history stay in private storage.

## Content migration

New-site sections use `v2.*` keys, so production sections are untouched. Defaults are
served until a section is first published. `python -m app.seed --sections` writes them
into the database if wanted.
