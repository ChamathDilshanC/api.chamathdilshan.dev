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

## Real integrations (2026-12-05)

"Blocked" means it was not run, so it has not passed.

| Area | Result | How |
|---|---|---|
| PostgreSQL 18.2 | Passed | Whole suite with `TEST_DATABASE_URL`; the e2e browser suites against an API on PostgreSQL |
| Alembic `0001`-`0011` | Passed | `test_postgres_migrations.py`: upgrade with content, check, downgrade, upgrade |
| Analytics collection and aggregation | Passed | Real browser visits to the built site, collected into PostgreSQL and read from the admin report. DNT, GPC, bots and foreign origins are dropped, and no address or user agent is stored |
| Publishing and revalidation | Passed | A publish calls the site's revalidation endpoint and the page changes |
| GitHub AI Studio: repository listing and analysis | Passed | Read-only against api.github.com, using GitHub's public sample account and no token |
| GitHub AI Studio: generation, AI providers and fallback | Blocked | No provider keys for testing. Fallback is covered by unit tests with stand-ins |
| Cloudinary image and video upload, restore drill, deletion | Blocked | Needs a separate test product environment and its key pair (see `CLOUDINARY.md`) |
| Google sign-in | Blocked | Needs an OAuth client with a localhost redirect and a test Google account |
| Email codes and contact delivery | Blocked | Needs a Resend test key and a test inbox. Contact goes through the backend to a stand-in mailer in e2e |
| Redis cache | Passed (stand-in) | `test_redis_cache.py` runs the cache against an in-memory Redis: hit, miss, expiry, tag invalidation, saves during a load, stampedes, outages, Preview isolation, TLS and response headers. Other suites run with `CACHE_ENABLED=false` |

## Services

Tests never reach the real Cloudinary account. Frontend: `npm run lint`, `npm run typecheck`,
`npm test`, `npm run build`, `npm run test:e2e` (use `--workers=1` if the browser reports
`ERR_INSUFFICIENT_RESOURCES`).
