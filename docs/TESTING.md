<!--
@file TESTING.md
@description How to run the checks and what was last observed.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# Testing

```bash
export APP_ENV=test SESSION_SECRET=ci-placeholder CACHE_ENABLED=false DATABASE_URL=sqlite+aiosqlite:///./ci.db
ruff check . && mypy app && alembic upgrade head && alembic check && pytest -q
```

Tests never reach the real Cloudinary account. Frontend: `npm run lint`, `npm run typecheck`,
`npm test`, `npm run build`, `npm run test:e2e` (use `--workers=1` if the browser reports
`ERR_INSUFFICIENT_RESOURCES`).
