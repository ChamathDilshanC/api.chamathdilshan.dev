<!--
@file CLOUDINARY.md
@description Namespace, inventory, backup, restore drill, cleanup and the legacy
media migration runbook, with the exact Cloudinary access each step needs.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
-->

# Cloudinary

## Namespace

New uploads go under `<CLOUDINARY_FOLDER>/portfolio-v2/{branding,home/hero,home/sections,about,projects,thoughts,contact,videos,seo,documents}`.
Originals are never altered; delivery adds format, quality and width transforms.

The inventory gives every file one of three namespaces:

| Namespace | Meaning |
|---|---|
| `v2` | Under `<CLOUDINARY_FOLDER>/portfolio-v2/`: uploaded for the new site |
| `legacy` | Elsewhere under `<CLOUDINARY_FOLDER>/`: uploaded for the old site |
| `external` | Outside this app's folder. Never planned for deletion |

## Live reference audit (2026-12-04)

A read-only pass over the live public API (`/api/content`, `/api/projects`, `/api/posts`,
`/api/skills`, `/api/experience` on `api.chamathdilshan.com`) found **47 referenced assets**
(42 images, 5 videos) under `chamathdilshan.dev/`: `journal/*` (23), `sections/*` (13),
`projects/*` (8), `experience/*` (2), `shared` (1). These must not be deleted.

This is not a full account inventory: unreferenced files, private documents, drafts and
other applications' files are not visible publicly. The full inventory needs the deployed
admin or approved read credentials. **No deletion is proposed yet.**

## Inventory

`GET /api/admin/media/inventory` (Admin, Media, Storage and cleanup) lists every file under
`<CLOUDINARY_FOLDER>/`:

- Both delivery types: `upload` (public files) and `authenticated` (the protected experience
  documents). Before 2026-12-05 only `upload` was listed, so the documents were missing
  from the inventory and from backups.
- Database records that Cloudinary no longer has are marked `missing`.
- Documents recorded on experience entries are listed even when Cloudinary cannot be
  reached.
- An authenticated file's `url` is always empty, so the inventory never hands out a
  protected address.

Each file carries the following:

| Field | Meaning |
|---|---|
| `usages` | Every stored document that points at the file: live content, drafts and earlier versions, with `state` and `site` |
| `pages` | The public pages that show it |
| `site` | `new` (v2 sections only), `classic` (old site's sections only), `both` (projects, articles, experience, skills, or sections of both sites), `none` (no live use) |
| `status` | `in-use`, `draft`, `history`, `unused`, `missing` |
| `tags`, `context` | Cloudinary tags and custom context, kept in backups |

The totals add these figures:

| Total | Meaning |
|---|---|
| `protected` | Authenticated documents |
| `legacy`, `legacyBytes` | Files outside `portfolio-v2/` |
| `legacyNeeded` | Legacy files the new site still shows. These must be re-uploaded through the v2 fields, or moved, before the legacy folders can be emptied |
| `classicOnly`, `classicOnlyBytes` | Files only the old site's sections use |
| `recoverableBytes` | Estimate of the storage that retiring the old site frees: unused, history-only and old-site-only files inside this app's folder. It is an estimate, because each file is checked again when a cleanup is planned |

## Access each step needs

Cloudinary key pairs belong to one product environment and are not scoped per endpoint. The
steps differ in which APIs they call:

| Step | Cloudinary API | Writes? |
|---|---|---|
| Inventory | Admin API `GET resources/{image,video,raw}/{upload,authenticated}` with `prefix`, `tags`, `context` | No |
| Status check | Admin API `GET ping` | No |
| Backup of public files | Plain delivery URLs (`res.cloudinary.com`) | No |
| Backup of protected documents | Signed download API (`api.cloudinary.com/v1_1/<cloud>/<type>/download`, `type=authenticated`, `expires_at` +10 min) | No |
| Restore drill | Upload API, then the download API, then `destroy` limited to `<folder>/restore-drill/` | Yes, test copies only |
| Restore | Upload API with `overwrite=false` | Yes, missing files only |
| Cleanup | `destroy` (with `type=authenticated` for documents) and `invalidate=true` | Yes, deletes |

What needs approval, and what is blocked today:

1. **Read-only inventory and backup of production.** This needs the production key pair
   in the API's environment (already there) and the deployed admin, or the same key pair
   on the machine that runs `cloudinary_backup.py`. The download step copies every
   original to local disk: approve the size shown in the inventory totals first.
2. **Real upload, restore and deletion tests.** Use a separate Cloudinary product environment
   (or account) for tests, with its own `CLOUDINARY_CLOUD_NAME`, key pair and
   `CLOUDINARY_FOLDER`. No such test environment is configured yet, so all real-Cloudinary tests
   are **blocked**. The workflow is tested only against in-memory stand-ins
   (`tests/unit/test_media_cleanup.py`).
3. **Deletion in production.** This needs `MEDIA_CLEANUP_ENABLED=true` on the API and the
   owner's explicit approval. After the new site is live, it also needs
   `MEDIA_CLASSIC_SITE_RETIRED=true` to free old-site-only files.

## Backup and restore

```bash
# 1. Admin: "Export inventory" (everything) or "Save backup list" (a cleanup selection).
# 2. Copy the originals and metadata. Protected documents need the key pair in the
#    environment; it is never printed.
python scripts/cloudinary_backup.py download cloudinary-inventory.json backup/
# 3. Re-read every file and compare with manifest.json.
python scripts/cloudinary_backup.py verify backup/
# 4. Prove the copy restores: uploads up to 3 copies (the smallest public files and
#    one protected document) to <folder>/restore-drill/<time>/, downloads them,
#    compares sha256 and deletes only those copies. --cloud must repeat
#    CLOUDINARY_CLOUD_NAME. Run it in the test environment first.
python scripts/cloudinary_backup.py restore-check backup/ --cloud <cloud-name>
# Recovery: put back files that are gone, at their original public ids. Never
# overwrites an existing file.
python scripts/cloudinary_backup.py restore backup/ --cloud <cloud-name> --public-id <id>
```

The backup folder holds the following:

| File | Contents |
|---|---|
| `<flattened-public-id>-<hash>.<format>` | Each original, byte for byte |
| `manifest.json` | Per file: `publicId`, `bytes`, `sha256`, `kind`, `format`, `deliveryType`, dimensions, duration, `createdAt`, `folder`, `namespace`, `site`, `tags`, `context`, `usages`, `pages` |
| `metadata.json` | The whole inventory as exported, including totals |

The cleanup step accepts only a manifest whose sizes match the planned files. Keep a
second copy of the folder off the machine that made it. URLs that embed an old version
number still resolve after a restore.

## Cleanup workflow

1. Admin, Media, Storage and cleanup: review the inventory and export it.
2. Select up to 100 files and run a dry run. A dry run changes nothing. It refuses:
   - files outside this app's folder;
   - protected prefixes;
   - files used by live content or drafts (marked "(old site)" for the old site's
     sections);
   - files needed by history, unless chosen;
   - missing files;
   - files newer than 24 h.
3. Back up and verify (above).
4. Load `backup/manifest.json`, type the confirmation phrase, delete.
5. Every deletion is re-checked against a fresh listing and written to the activity log
   with its kind and delivery type. CDN copies are invalidated.

Deletion is refused unless `MEDIA_CLEANUP_ENABLED=true`. Keep it false until the new site is
populated, verified and deployed, and cleanup is explicitly approved. Set
`MEDIA_CLEANUP_PROTECT` to comma-separated public-id prefixes to shield.

## Legacy media migration runbook

Each step is gated on the previous one. Production steps need the owner's approval.

1. **Inventory.** Deploy the API, open the inventory and export it. Record `count`,
   `bytes`, `protected`, `legacy`, `legacyNeeded` and `recoverableBytes`.
2. **Back up everything.** Run `download` on the full export, then `verify`. Store a
   second copy.
3. **Prove restoration.** Run `restore-check` in the test environment with a test backup,
   then in production (its copies stay inside `restore-drill/` and are removed).
4. **Populate the new site.** Upload new artwork through the v2 fields (they choose
   `portfolio-v2/...`) until `legacyNeeded` reaches the number you accept to keep. Shared
   project, article and experience media can stay where they are; they are not old-site
   only. "Organize folders" moves and rewrites existing files; do not run it in production
   before a backup and approval.
5. **Verify and deploy the new site.** Every page renders from the CMS (see the frontend
   `docs/frontend/CMS_COVERAGE.md`).
6. **Retire the old site** (approval). Set `MEDIA_CLASSIC_SITE_RETIRED=true`. Old-site-only
   files, and the old sections' earlier versions, stop blocking a plan. Files the new site
   shows stay protected.
7. **Re-export and back up again**, then dry-run in batches of up to 100. Compare the eligible
   bytes with `recoverableBytes`.
8. **Delete** (approval). Set `MEDIA_CLEANUP_ENABLED=true`, run the batches, check the
   activity log, then set it back to `false`.

Never run an account-wide delete, and never delete outside `<CLOUDINARY_FOLDER>/`.
