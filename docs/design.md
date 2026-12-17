# Design doc (Phase 1 gate)

## Problem
Customers define an embeddable widget (signup form, contact form, CTA, popover), paste **one `<script>` line** on any site, and
receive validated, spam-filtered, geo-enriched submissions in an owner dashboard. The public internet is the input: untrusted,
cross-origin, bursty.

## Three request paths (kept separate in code)
| Actor | Path | Properties |
|---|---|---|
| Owner | `/api/v1/*` (widgets CRUD, embed, dashboard) | Authenticated (API key), tenant-isolated, **no CORS** |
| Customer site | `GET /widget.js?id=` -> `/static/widget.vN.js` -> `GET /widgets/{id}/config` | Public, cached, CORS `*` |
| Visitor | `POST /submissions` | Public, CORS + preflight, validated, rate-limited, spam-filtered |

## Data model (PostgreSQL / SQLite, SQL migrations in `migrations/`)
- `tenants(id, email unique, password_hash, api_key_hash unique)` - API keys stored only as SHA-256.
- `widgets(id, tenant_id FK, type, title, description, button_text, success_message, fields json, display json, allowed_origins json, notify_email, webhook_url, ...)`
  index `(tenant_id, created_at)`.
- `submissions(id, widget_id FK, tenant_id FK, data json, ip, country, country_code, city, geo_provider, page_url, idempotency_key, created_at)`
  `UNIQUE(widget_id, idempotency_key)`; indexes `(tenant_id, created_at)`, `(widget_id, created_at)`, `(tenant_id, country)`.
- `jobs(id, kind, payload, status, attempts, max_attempts, run_at, last_error)` - DB-backed queue, index `(status, run_at)`.

## Submission pipeline (cheapest check first)
per-IP rate limit -> Content-Type -> body size cap (streamed) -> JSON parse -> envelope validation (pydantic) -> widget lookup (404)
-> origin allow-list (403) -> per-widget rate limit (429) -> honeypot (silent drop) -> per-widget field validation (422)
-> idempotency check -> geo chain A -> B -> none -> INSERT -> enqueue email/webhook jobs (after commit, failure swallowed).

## Failure philosophy
Anything non-critical (geo, email, webhook, job enqueue) is wrapped so it can degrade the *result* (no geo, retried email) but never
the *response*. Webhook/email run in a background worker with exponential backoff; after `max_attempts` the job is `dead` and an
`ALERT` line is logged.

## Explicit non-goals
- No visual form builder, no real CDN/domain/hosting, no CAPTCHA/proof-of-work (honeypot + rate limits only), no WebSocket dashboard UI.
