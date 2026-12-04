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

## Not verified here

Real Google sign-in and email delivery (no credentials in the local environment). Both are
covered by existing tests with stand-ins.
