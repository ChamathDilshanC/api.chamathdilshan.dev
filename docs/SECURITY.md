<!--
@file SECURITY.md
@description Authentication and the security measures added by this work.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
-->

# Security

## Sign-in (unchanged)

Google OpenID Connect limited to the owner, then an emailed 6-digit code, then a server-side
session cookie (HttpOnly, SameSite=Lax, Secure outside development). Every admin route is
authorised on the API.

## Added

- Uploads are verified with Cloudinary's Admin API; a rejected new file is removed.
- SVG is parsed and refused if active; allowed formats are part of the upload signature.
- Preview passes are signed, short-lived, die with the session and travel in a form body and
  an HttpOnly cookie, never a URL. The frontend CSP is unchanged.
- Cleanup: off by default, dry run, sealed plan (15 minutes), backup manifest, typed phrase,
  re-check, audit record, never outside the application folder.
- Analytics collector: origin allow-list, size and rate limits.
- Inline Markdown in articles builds elements only; unsafe link schemes are dropped.

- Protected experience documents are fetched by the API and streamed, because signed
  Cloudinary URLs for authenticated assets do not expire. Redirects are refused, only
  image types are served, and responses are sandboxed, not frameable and not indexed.
  A viewer can still capture what is on screen.
- A document removed from a company stays in private storage while a draft or revision
  can restore it; it is not publicly reachable.
- Rate limits: contact has a total cap across addresses (`RATE_LIMIT_CONTACT_TOTAL_PER_HOUR`,
  40) and documents a per-address cap (`RATE_LIMIT_DOCUMENTS_PER_MINUTE`, 60). Counters
  live in process memory, so each instance counts separately.
- Draft content is only readable with an owner session or a preview pass.
- Article bodies are stored as a validated JSON tree with an allow-list of blocks, marks,
  attributes and address schemes; the frontend builds elements from it and parses no HTML.

## Not verified here

Real Google sign-in and email delivery (no credentials in the local environment). Both are
covered by existing tests with stand-ins.
