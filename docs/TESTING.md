<!--
@file TESTING.md
@description How to run the checks and what was last observed.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
-->

# Testing

```bash
export APP_ENV=test SESSION_SECRET=ci-placeholder CACHE_ENABLED=false DATABASE_URL=sqlite+aiosqlite:///./ci.db
ruff check . && mypy app && alembic upgrade head && alembic check && pytest -q
```

## PostgreSQL

Both runs need a local database made for tests. Remote hosts are refused, and every
table in the database is dropped.

```bash
# A throwaway cluster, so the installed service and its password are not needed.
initdb -D ./pg -U itest --auth=trust && pg_ctl -D ./pg -o "-p 55432" start
createdb -h 127.0.0.1 -p 55432 -U itest cms_itest
createdb -h 127.0.0.1 -p 55432 -U itest cms_migrate
# The whole suite on PostgreSQL:
TEST_DATABASE_URL=postgresql+asyncpg://itest@127.0.0.1:55432/cms_itest pytest -q
# Upgrade from the released revision with content, downgrade, upgrade again:
MIGRATION_DATABASE_URL=postgresql+asyncpg://itest@127.0.0.1:55432/cms_migrate   pytest -q tests/integration/test_postgres_migrations.py
```

Without `MIGRATION_DATABASE_URL` the migration test is skipped, never passed.

## Services

Tests never reach the real Cloudinary account. Frontend: `npm run lint`, `npm run typecheck`,
`npm test`, `npm run build`, `npm run test:e2e` (use `--workers=1` if the browser reports
`ERR_INSUFFICIENT_RESOURCES`).
