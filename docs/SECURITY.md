<!--
@file SECURITY.md
@description Authentication and the security measures added by this work.
@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-05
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

## Verified on 2026-12-05

Run against the production build of the site and this API on a local machine. Browser
security stayed on throughout: no `bypassCSP` and no disabled web security.

| Area | Result |
|---|---|
| Content Security Policy | Every page sends a fresh nonce with `'strict-dynamic'` and no `unsafe-inline` or `unsafe-eval`, plus `object-src 'none'`, `base-uri 'self'`, `frame-ancestors 'none'` and `form-action 'self'`. Injected into the server's HTML, these did not run: an inline `<script>`, an `onerror` handler, a `javascript:` link and a foreign script. The browser reported the violations |
| Hardening headers | HSTS, `nosniff`, `X-Frame-Options: DENY`, `strict-origin-when-cross-origin` |
| CORS | Only the site's origin gets `Access-Control-Allow-Origin`, with credentials; other origins get nothing |
| CSRF | With a valid session, a state change from another origin, from no origin, or with a foreign `Referer` returns 403 |
| Authentication and authorization | Admin endpoints return 401 without a session and with a forged cookie. Admin pages send visitors to sign in |
| Session cookie | `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age`; `Secure` outside development (`test_auth.py`) |
| Drafts and preview | Public endpoints never show drafts. Every `/api/preview/*` endpoint refuses missing or forged passes, and the site's preview route refuses a forged pass without enabling draft mode |
| Protected documents | No public answer contains a storage address |
| Uploads | Signing needs a session. A forged upload record is refused. Wrong formats, sizes and shapes are refused (`test_media_validation.py`, browser upload checks) |
| Rich text | Unsafe markup is stripped in the editor, refused by the API and sanitised when rendered (`richtext` browser suite) |
| Rate limiting | The contact form returns 429 after its hourly allowance. Analytics collection is limited per address |
| Analytics privacy | No address, user agent or raw session id is stored. DNT, GPC, bots and other origins are dropped (browser round trip on PostgreSQL) |
| Dependencies | `pip-audit`: no known vulnerabilities in 63 packages. `npm audit`: 20 advisories (4 critical) fixed, none left |
| Secrets | Every added line in the history of both integration branches was scanned for key, token, password and connection-string patterns: none found |

## Not verified here

Real Google sign-in and email delivery (no credentials in the local environment). Both are
covered by existing tests with stand-ins.
