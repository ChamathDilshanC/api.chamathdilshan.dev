<!--
@file CLOUDINARY.md
@description Namespace, inventory, backup, cleanup and recovery.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# Cloudinary

## Namespace

New uploads go under `<CLOUDINARY_FOLDER>/portfolio-v2/{branding,home/hero,home/sections,about,projects,thoughts,contact,videos,seo,documents}`.
Originals are never altered; delivery adds format, quality and width transforms.

## Live reference audit (2026-12-04)

A read-only pass over the live public API (`/api/content`, `/api/projects`, `/api/posts`,
`/api/skills`, `/api/experience` on `api.chamathdilshan.com`) found **47 referenced assets**
(42 images, 5 videos) under `chamathdilshan.dev/`: `journal/*` (23), `sections/*` (13),
`projects/*` (8), `experience/*` (2), `shared` (1). These must not be deleted.

This is not a full account inventory: unreferenced files, private documents, drafts and
other applications' files are not visible publicly. The full inventory needs the deployed
admin or approved read credentials. **No deletion is proposed yet.**

## Cleanup workflow

1. Admin, Media, Storage and cleanup: review the inventory and export it.
2. Select files and run a dry run. Refused: outside this app's folder, protected prefixes,
   used by live content or drafts, needed by history (unless chosen), missing, newer than 24 h.
3. Back up: `python scripts/cloudinary_backup.py download cleanup-list.json backup/`, then
   `python scripts/cloudinary_backup.py verify backup/`. Keep a second copy off this machine.
4. Load `backup/manifest.json`, type the confirmation phrase, delete.
5. Every deletion is re-checked and written to the activity log. CDN copies are invalidated.

Deletion is refused unless `MEDIA_CLEANUP_ENABLED=true`. Keep it false until the new site is
populated, verified, deployed and cleanup is explicitly approved. Set
`MEDIA_CLEANUP_PROTECT` to comma-separated public-id prefixes to shield.

## Recovery

Re-upload from the backup folder with the original public id from `manifest.json`. URLs
that embed an old version number still resolve to the re-uploaded file.

## Migration to the new namespace

Upload new artwork through the v2 fields (they choose the folder). "Organize folders" moves
and rewrites existing files; do not run it in production before a backup and approval.
