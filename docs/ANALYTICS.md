<!--
@file ANALYTICS.md
@description First-party analytics: what is collected and how it is limited.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# Analytics

Vercel Web Analytics was considered. Reading it by API needs the product enabled on the
account, a token, a project id and a plan retention window, so a small first-party store
was built instead.

| Topic | Behaviour |
|---|---|
| Events | page view, visible time, outbound click, contact action |
| Identity | Keyed hash of day, address and browser; changes daily; address never stored |
| Session | Random per-tab id, hashed |
| Excluded | Bots, Do Not Track, Global Privacy Control, admin and API paths, localhost in production, the owner's browser |
| Stored | Route (no query string), referrer host, source, device class, browser family, country header |
| Dedupe and limits | 10 s window; `RATE_LIMIT_ANALYTICS_PER_MINUTE`; 2 KB body |
| Retention | `ANALYTICS_RETENTION_DAYS` (400) |
| Day boundary | `ANALYTICS_UTC_OFFSET_MINUTES` (330, Sri Lanka) |

Figures appear only from the day collection starts. The public privacy policy text was
updated to describe this; the owner should review that wording before release.
