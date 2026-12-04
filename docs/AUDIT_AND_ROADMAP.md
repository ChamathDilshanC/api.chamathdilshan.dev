<!--
@file AUDIT_AND_ROADMAP.md
@description Phase A audit of the existing system and the status of each phase.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# Audit and roadmap

## What existed before this work

| Area | State found |
|---|---|
| API | FastAPI with section, project, post, skill, experience, media, Studio, auth, audit and contact routes |
| Database | PostgreSQL (Supabase) in production, SQLite locally, Alembic head `0005_ai_provider_metadata` |
| Admin | Schema-driven forms, immediate publish only, no drafts or history |
| New frontend (PR #72) | Redesigned public site reading local fixtures; admin UI present but not styled for it |
| Media | Signed browser uploads; the API trusted browser-reported file facts |
| Analytics | None first-party |
| Static template port (`feat/vertical-portfolio-port`) | Contains third-party template code and assets and removes the admin; kept local, not merged |

## Roadmap and status

| Phase | Scope | Status |
|---|---|---|
| B | Connect the new frontend to the existing API | Done, tested locally |
| C | Media inventory, backup, cleanup workflow | Built and tested against test assets. Production inventory and any deletion are pending approval |
| D | Admin redesign | Done, tested locally |
| E | Editable public content | Done for the sections and collections listed in `API.md` |
| F | Drafts, preview, history | Done, tested locally |
| G to I | Media requirements, uploads, library | Done, tested locally |
| J, K | Analytics and system health | Done, tested locally |
| L | GitHub AI Studio | Preserved; unit tests pass. Live AI generation not exercised (no provider keys locally) |
| M | Sign-in screens | Restyled; policy unchanged |
| N | Migrations 0006 to 0008 | Additive; upgrade and downgrade verified on SQLite only |
| O, P | Caching and performance | On-demand revalidation verified locally; field performance not measured |
| Release | Push, review, deploy, production migration | Not started; needs explicit approval |

## Known limitations

- Admin uses the project's own primitives and Tabler icons; shadcn/ui and Lucide were not added.
  Only the line chart comes from the `@spell` registry (MIT).
- Cropping is by focal point; there is no destructive crop tool.
- "Returning visitors" is not measured, by design.
- The cleanup step accepts a backup manifest as the owner's statement; run
  `scripts/cloudinary_backup.py verify` to prove the files.
- Articles have one author, the site owner, per the existing ownership rules.
- The local test run used an in-memory stand-in for Cloudinary.
