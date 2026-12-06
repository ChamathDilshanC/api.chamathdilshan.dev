<!--
@file DEPLOYMENT.md
@description Environment variables, release order and rollback.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-07
-->

# Environment and deployment

## New API variables (all optional, safe defaults)

| Variable | Default | Meaning |
|---|---|---|
| `MEDIA_CLEANUP_ENABLED` | `false` | Allows permanent deletion |
| `MEDIA_CLEANUP_PROTECT` | empty | Public-id prefixes never deleted |
| `MEDIA_CLASSIC_SITE_RETIRED` | `false` | Old-site-only files may be planned for deletion (after launch and approval) |
| `ANALYTICS_RETENTION_DAYS` | `400` | Event retention |
| `ANALYTICS_UTC_OFFSET_MINUTES` | `330` | Reporting day boundary |
| `RATE_LIMIT_ANALYTICS_PER_MINUTE` | `120` | Collector limit per address |

The frontend needs `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_SITE_URL` and
`CACHE_REVALIDATE_SECRET` (matching the API). `ALLOWED_ORIGINS` on the API must list the site.

`CACHE_REVALIDATE_SECRET` must be byte-identical on both Vercel projects. Both are stored as
sensitive, so `vercel env pull` cannot read them back: a local `.env.vercel` may hold an
older value, and the site then answers a local script's revalidation with HTTP 403 while
production publishes keep working. Check the real pair in the admin (Integrations, "Page
revalidation"), not from a local file. After changing content outside the admin, use the
admin's "Refresh caches": it runs on the API with the production secret and Redis.
A preview deployment on another host needs its origin allowed and its API host in the CSP.

## Release order (each step needs approval)

1. Push both branches and open pull requests; CI must pass.
2. Back up the database and Cloudinary originals.
3. Run migrations on staging, then production (`DATABASE.md`).
4. Deploy the API; check health and admin.
5. Fill the `v2.*` sections and upload media; verify with preview.
6. Deploy the frontend; verify revalidation, sign-in, uploads and analytics.
7. Only then consider cleanup (`CLOUDINARY.md`).

## Rollback

Redeploy the previous frontend and API builds. The schema changes are additive and may stay.

## Licensing

Do not publish the static template port branch: it holds third-party template code and media.
The new frontend branch is an original implementation; review image licences before release.
