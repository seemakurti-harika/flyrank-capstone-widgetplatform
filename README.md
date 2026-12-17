# Embeddable Widget & Lead-Capture Platform

FlyRank Backend Track capstone. A customer defines a widget through an authenticated API, pastes **one line of `<script>`** on any
website, and every visitor submission is validated, rate-limited, spam-filtered, geo-enriched, stored, and shown on a tenant-isolated
dashboard API. Python 3.12 - FastAPI - SQLAlchemy Core - PostgreSQL (SQLite for quick local runs/tests).

```html
<script src="http://localhost:8000/widget.js?id=demo-signup"></script>
```

## Architecture

```
 Widget owner (API key)                     Customer website (ANY origin)                 Visitor
        |                                            |                                       |
        v                                            v  <script src=/widget.js?id=..>        v
 /api/v1/widgets  (CRUD, embed)            GET /widget.js        (loader, max-age=300)   POST /submissions
 /api/v1/dashboard/* (stats, rows)         GET /static/widget.vN.js (immutable, 1y)        (public, CORS + preflight)
        |  no CORS, tenant-scoped          GET /widgets/{id}/config (max-age=60, ETag)           |
        |                                            |                                          v
        |                                            +--> renders form in the page   per-IP rate limit -> 429
        |                                                                            size cap -> 413 | JSON -> 400
        v                                                                            validation -> 422 | widget 404
 +---------------- app/http  (routes, CORS+size middleware, auth dep)                origin allow-list -> 403
 |                                                                                    per-widget rate limit -> 429
 +---------------- app/services (rules: widgets, submissions, accounts, notifier)    honeypot -> silent drop
 |                                                                                    idempotency-key -> replay
 +---------------- app/data (Repo: SQL only, every tenant query scoped)               geo: provider A -> B -> none
 |                                                                                    INSERT submission
 +---------------- app/providers (geo A, geo B, mocks)                                enqueue jobs --> worker thread
 +---------------- app/jobs (queue worker: retries, backoff, dead + ALERT)                   |  email / webhook
                                                                                              v  (may fail, never blocks)
                          PostgreSQL: tenants, widgets, submissions, jobs  <--------- retried with exponential backoff
```

## Run it (one command + seed)

```bash
docker compose up --build                                   # API :8000, Postgres, Mailpit UI :8025, demo "customer site" :5500
docker compose run --rm app python -m scripts.seed          # demo tenants + widgets
open http://localhost:5500                                  # widget renders on a DIFFERENT origin than the API
python -m scripts.prove http://localhost:8000               # (needs `pip install httpx`) runs all six acceptance probes
```

No Docker? `pip install -r requirements-dev.txt && python -m scripts.seed && uvicorn app.main:create_app --factory --port 8000`
(SQLite, file `data/dev.db`), then `python -m http.server 5500 --directory demo`.

Demo credentials (seed data only): `Authorization: Bearer fw_demo_key_tenant_a` (owns `demo-signup`), `fw_demo_key_tenant_b` (owns `demo-contact`).
Interactive API docs: <http://localhost:8000/docs>.

Tests (deterministic, no network): `pytest -q`. Run them on Postgres too: `TEST_DATABASE_URL=postgresql+psycopg://... pytest -q`.

## API

| Method & path | Auth | Purpose |
|---|---|---|
| `POST /api/v1/auth/register` `{email,password}` | - | Create tenant; returns the API key **once** (stored only as a hash) |
| `POST /api/v1/auth/login` | - | Verify credentials, **rotate** and return a new API key |
| `POST /api/v1/widgets` -> 201 | key | Create widget (returns `embed_snippet`) |
| `GET /api/v1/widgets`, `GET /api/v1/widgets/{id}` | key | List / read own widgets |
| `PATCH /api/v1/widgets/{id}` | key | Partial update (merged result is re-validated) |
| `DELETE /api/v1/widgets/{id}` -> 204 | key | Delete (cascades submissions) |
| `GET /api/v1/widgets/{id}/embed` | key | The one-line snippet |
| `GET /api/v1/dashboard/submissions?widget_id&limit&offset` | key | Paginated submissions |
| `GET /api/v1/dashboard/stats?widget_id&days` | key | total, per-widget counts, counts over time, geo breakdown |
| `GET /widget.js?id=` | public | Loader (`max-age=300`) that injects the current versioned bundle |
| `GET /static/widget.vN.js` | public | Bundle, `max-age=31536000, immutable` (new release = new URL) |
| `GET /widgets/{id}/config` | public | Small config JSON, `max-age=60`, `ETag`/304, no owner-private fields |
| `POST /submissions` | public | `{widget_id, data:{...}, hp_website?, page_url?}` + optional `Idempotency-Key` header |
| `POST /admin/faults` | `X-Admin-Token` | **Proof tooling**: `{"geo_a_down":true,"geo_b_down":true,"notifier_down":true}`; 404 unless `ENABLE_FAULT_INJECTION=true` |

All errors share one shape: `{"error": {"code", "message", "details"?}}`. Status codes: 400 bad JSON / header, 401 auth, 403 origin,
404 unknown or not-yours, 413 too large, 415 wrong content type, 422 validation, 429 rate limited (with `Retry-After`).

### Submission example
```bash
curl -i -X POST http://localhost:8000/submissions -H 'Origin: http://localhost:5500' -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: my-retry-key-001' \
  -d '{"widget_id":"demo-signup","data":{"name":"Ada","email":"ada@example.com"}}'
```

## Design decisions worth knowing
- **CORS is split by surface.** Public endpoints answer preflight and send `Access-Control-Allow-Origin: *`; the owner API sends no CORS
  headers at all, so a malicious page cannot drive it from a visitor's browser. Per-widget `allowed_origins` is an optional allow-list.
- **Tenant isolation is in SQL**, not the UI: every tenant-owned query has `AND tenant_id = :t`; foreign ids return 404 (no existence leak).
- **Rate limiting** is a token bucket (per IP first, so floods never reach the DB; then per widget, so a distributed flood is still capped).
- **Honeypot** returns the same 201 as a real submission and stores nothing, so bots get no signal.
- **Idempotency**: `UNIQUE(widget_id, idempotency_key)` + a race-safe replay path; the bundled widget reuses its key across retries.
- **Side effects** are DB-backed jobs (outbox-style): retries with exponential backoff, `dead` status and an `ALERT` log line when exhausted.
- **Secrets**: only env vars; API keys hashed; passwords scrypt-hashed; nothing secret is logged; webhooks refuse private IPs (SSRF guard).

## Limitations (honest)
- Rate limiter and geo cache are in-process memory: correct for one instance, would need Redis for several.
- `TRUST_PROXY=true` (set in the demo compose so `curl` can simulate client IPs) must only be used behind exactly one trusted proxy.
- Jobs are enqueued right after the submission commits (not in the same transaction): a crash in that gap loses one notification, never the submission.
- Admin-API body size is capped by `Content-Length` only (the public endpoint also caps chunked streams).
- The widget UI is deliberately minimal; no visual form builder, CAPTCHA, or real-time dashboard (see `docs/design.md` non-goals).
