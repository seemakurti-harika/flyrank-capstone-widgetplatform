# EVIDENCE

One proof per Section 6 requirement. Two kinds of proof are used:
1. **Live transcript** - `python -m scripts.prove` against a running server (full output below; re-run it yourself with `docker compose up` + seed).
2. **Automated tests** - `pytest -q` -> `24 passed`
| Requirement | Proof |
|---|---|
| Authenticated CRUD, no auth rejected | Transcript "Auth" + "CRUD" sections; `tests/test_widgets_auth.py::test_requires_auth`, `::test_crud_and_status_codes` |
| Tenant isolation | Transcript "Multi-tenant isolation" (tenant B gets 404 on every A resource); `test_tenant_isolation` |
| Embed snippet per widget | Transcript: create -> `embed_snippet`; `GET /api/v1/widgets/{id}/embed`; `test_crud_and_status_codes` |
| Config: small payload + cache headers | Transcript: `Cache-Control: public, max-age=60, stale-while-revalidate=300`, ETag, 496 bytes, 304 on revalidation; `test_config_cache_headers_and_etag` |
| Versioned bundle | Transcript: `/static/widget.v1.js` -> `max-age=31536000, immutable`; loader `max-age=300` points at the newest `widget.vN.js`; `test_loader_and_versioned_bundle` |
| Widget renders on a second origin | `demo/index.html` served on `:5500`, API on `:8000` (`docker compose up`; see README). Cross-origin protocol proven by preflight + POST transcript below and `test_preflight`, `test_cors_on_actual_and_error_responses_but_not_admin` |
| CORS + preflight | Transcript "preflight: 204 {...access-control-allow-origin: *...}"; PROBE 1 shows the POST carrying the CORS header |
| Validation, malformed/oversized -> 4xx JSON | PROBE 2 transcript (400 / 422 / 413); `test_malformed_payloads_are_4xx_json_never_500` (12 hostile payloads), `test_oversized_payload_413` (incl. chunked, no Content-Length) |
| Valid submissions stored, right widget + tenant | PROBE 1 transcript (row visible via dashboard API); `test_valid_submission_stored_and_visible` |
| Rate limiting -> 429, service stays up | PROBE 3: 40 rapid requests -> `{201: 10, 429: 30}`, `Retry-After: 1`, a different visitor and the same IP after refill both get 201; `test_rate_limit_burst_then_recovery`, `test_per_widget_rate_limit` |
| Spam control (honeypot) | PROBE 6: honeypot submission looks successful, dashboard total unchanged; `test_honeypot_silently_dropped` |
| Geo fallback chain | PROBE 4: A down -> `Germany/Berlin via mock-b`; both down -> stored with `country: None`; `test_geo_fallback_chain`, `test_geo_provider_raising_unexpectedly_still_stores` |
| Failing email/webhook does not block | PROBE 5 + server log below; `test_failing_side_effect_does_not_block_submission_and_is_retried`, `test_enqueue_failure_does_not_break_submission` |
| Shared req: background job + retries + failure alert | Log below (retry with backoff); `test_failing_side_effect...` asserts job ends `dead` after 3 attempts with an `ALERT` log; `test_job_recovers_when_dependency_returns` |
| Shared req: idempotency | Transcript "Idempotency": 201 then 200 `replayed:true`, one row; `test_idempotency_key_stores_once` |
| Shared req: migrations + indexes | `migrations/001_init.sql` (applied on startup, recorded in `schema_migrations`) |
| Shared req: secrets clean | `.env` git-ignored, `.env.example` committed, API keys stored as SHA-256, passwords scrypt |
| Dashboard analytics | Transcript "Dashboard stats"; `test_dashboard_stats` |

## Live transcript (`python -m scripts.prove`, SQLite-backed server, mock geo providers)
```text
=== Auth: requests without valid auth are rejected ===
  -> 401 {"error":{"code":"unauthorized","message":"Missing API key"}}
  [PASS] no key -> 401
  [PASS] bad key -> 401

=== Embed snippet + widget CRUD ===
  -> 201 {"id":"bd7b540011a0","type":"contact_form","title":"Proof widget","description":"","button_text":"Submit","success_message":"Thanks!","fields":[{"name":"email","label":"Email","type":"email","required":true,"max_length":500}],"display":{"position":"inline","delay_seconds":0,"theme_color":"#2563eb"},...
  [PASS] create -> 201 with embed_snippet
  [PASS] update -> 200
  [PASS] delete -> 204

=== Multi-tenant isolation (tenant B vs tenant A's widget 'demo-signup') ===
  [PASS] B GET /api/v1/widgets/demo-signup -> 404
  [PASS] B PATCH /api/v1/widgets/demo-signup -> 404
  [PASS] B DELETE /api/v1/widgets/demo-signup -> 404
  [PASS] B GET /api/v1/dashboard/submissions?widget_id=demo-signup -> 404
  [PASS] B's widget list does not contain A's widget

=== Widget delivery: cache headers, versioned bundle, CORS ===
  -> 200 {"id":"demo-signup","type":"signup_form","title":"Join the Acme Coffee newsletter","description":"Get a free espresso on your first visit.","button_text":"Sign me up","success_message":"You're in! Check your inbox.","fields":[{"name":"name","label":"Name","type":"text","required":true,"max_length":5...
  Cache-Control: public, max-age=60, stale-while-revalidate=300 | ETag: "8ea9613de5752513" | ACAO: * | bytes: 496
  [PASS] config has Cache-Control max-age
  [PASS] conditional GET -> 304
  loader Cache-Control: public, max-age=300
  loader: (function(){var s=document.currentScript;if(!s)return;var u=new URL(s.src);var id=u.searchParams.get("id");if(!id)return;var b=document.createElement("script"); ...
  bundle Cache-Control: public, max-age=31536000, immutable
  [PASS] versioned bundle is immutable
  preflight: 204 {'access-control-allow-methods': 'GET, POST, OPTIONS', 'access-control-allow-headers': 'Content-Type, Idempotency-Key, If-None-Match', 'access-control-max-age': '86400', 'access-control-allow-origin': '*', 'access-control-expose-headers': 'Retry-After, ETag'}
  [PASS] preflight OPTIONS handled

=== PROBE 1: valid cross-origin submission -> stored, 2xx, visible in dashboard ===
  -> 201 {"id":"70b2942a5f414ee9afc841c43f036ac6","status":"received"} 
  [PASS] POST 201 with CORS header
  [PASS] dashboard total increased by 1
  latest row: {"id": "70b2942a5f414ee9afc841c43f036ac6", "widget_id": "demo-signup", "data": {"name": "Ada", "email": "ada@example.com"}, "ip": "203.0.113.1", "country": "United States", "country_code": "US", "city": "Mountain View", "geo_provider": "mock-a", "page_url": null, "created_at": "2026-12-17T07:02:12.089+00:00"}

=== PROBE 2: malformed + oversized payloads -> clean 4xx JSON, never 500 ===
  -> 400 {"error":{"code":"invalid_json","message":"Request body is not valid JSON"}}
  [PASS] malformed JSON -> 400
  -> 422 {"error":{"code":"validation_failed","message":"Submission validation failed","details":[{"field":"name","message":"required"},{"field":"email","message":"invalid email address"}]}}
  [PASS] invalid fields -> 422
  -> 413 {"error":{"code":"payload_too_large","message":"Body exceeds 16384 bytes"}}
  [PASS] oversized -> 413

=== PROBE 3: burst -> 429s, service stays up, normal request succeeds right after ===
  status codes over 40 rapid requests from one IP: {201: 10, 429: 30} | Retry-After: 1
  [PASS] 429s appeared
  [PASS] a normal visitor right after the burst succeeds (201)
  [PASS] the flooding IP is served again after the bucket refills

=== PROBE 4: geo fallback chain ===
  -> 201 {"id":"4911dacfb6f046268822b2ad3d40d890","status":"received"} 
  row: Germany Berlin via mock-b
  [PASS] provider A down -> provider B enriched
  -> 201 {"id":"94cd8715c4674797a5957e57c6a286bb","status":"received"} 
  row: None None
  [PASS] both down -> stored without geo

=== PROBE 5: failing email/webhook side effect does not block the submission ===
  -> 201 {"id":"d51bf545ca8f44f59de962f257f93366","status":"received"} 
  [PASS] submission 201 and stored while notifier is down
  (the worker retries the failed email job with backoff; see server log: 'job ... failed (attempt 1/5), retry in 2.0s')

=== PROBE 6: honeypot ===
  -> 201 {"id":"2cdc5b3f54744a77a99c63e72fb02202","status":"received"} 
  [PASS] honeypot submission not stored

=== Idempotency: retried submission is stored once ===
  -> 201 {"id":"602ba2ce3d034651ac1be41c2f30b5eb","status":"received"} 
  -> 200 {"id":"602ba2ce3d034651ac1be41c2f30b5eb","status":"received","replayed":true} 
  [PASS] same key twice -> one row

=== Dashboard stats ===
  {"days": 30, "as_of": "2026-12-17T07:02:16.859+00:00", "total": 17, "per_widget": [{"widget_id": "demo-signup", "title": "Join the Acme Coffee newsletter", "count": 17}], "over_time": [{"date": "2026-12-17", "count": 17}], "geo": [{"country": "United States", "count": 15}, {"country": "Germany", "count": 1}, {"country": "Unknown", "count": 1}]}
  [PASS] stats endpoint works

RESULT: ALL CHECKS PASSED
```
## Server log excerpt (background worker retrying the failed email job)
```text
2026-12-17 12:32:15,705 WARNING jobs: job d99db1d0af264830a09451f73eaa1e71 (send_email) failed (attempt 1/5), retry in 2.0s: RuntimeError: simulated email outage
2026-12-17 12:32:15,712 WARNING jobs: job 5290a1067c214481b273d315ea1693e5 (send_email) failed (attempt 1/5), retry in 2.0s: RuntimeError: simulated email outage
2026-12-17 12:32:15,716 WARNING jobs: job 493d7338bc704c5bb16b5658c4af100f (send_email) failed (attempt 1/5), retry in 2.0s: RuntimeError: simulated email outage
2026-12-17 12:32:15,719 WARNING jobs: job 9580f299c7fe4b898644efa4e8f61362 (send_email) failed (attempt 1/5), retry in 2.0s: RuntimeError: simulated email outage
2026-12-17 12:32:16,815 INFO submissions: honeypot tripped for widget demo-signup
```

## Automated tests
```text
                                                                                                                                     

tests/test_delivery_cors.py::test_config_cache_headers_and_etag PASSED                                                                                              [  4%]
tests/test_delivery_cors.py::test_loader_and_versioned_bundle PASSED                                                                                                [  8%]
tests/test_delivery_cors.py::test_preflight PASSED                                                                                                                  [ 12%]
tests/test_delivery_cors.py::test_cors_on_actual_and_error_responses_but_not_admin PASSED                                                                           [ 16%]
tests/test_delivery_cors.py::test_allowed_origins PASSED                                                                                                            [ 20%]
tests/test_resilience.py::test_geo_fallback_chain PASSED                                                                                                            [ 25%]
tests/test_resilience.py::test_geo_provider_raising_unexpectedly_still_stores PASSED                                                                                [ 29%]
tests/test_resilience.py::test_fault_endpoint_hidden_without_token PASSED                                                                                           [ 33%]
tests/test_resilience.py::test_failing_side_effect_does_not_block_submission_and_is_retried PASSED                                                                  [ 37%]
tests/test_resilience.py::test_job_recovers_when_dependency_returns PASSED                                                                                          [ 41%]
tests/test_resilience.py::test_enqueue_failure_does_not_break_submission PASSED                                                                                     [ 45%]
tests/test_resilience.py::test_dashboard_stats PASSED                                                                                                               [ 50%]
tests/test_submissions.py::test_valid_submission_stored_and_visible PASSED                                                                                          [ 54%]
tests/test_submissions.py::test_malformed_payloads_are_4xx_json_never_500 PASSED                                                                                    [ 58%]
tests/test_submissions.py::test_oversized_payload_413 PASSED                                                                                                        [ 62%]
tests/test_submissions.py::test_field_too_long_is_422 PASSED                                                                                                        [ 66%]
tests/test_submissions.py::test_honeypot_silently_dropped PASSED                                                                                                    [ 70%]
tests/test_submissions.py::test_idempotency_key_stores_once PASSED                                                                                                  [ 75%]
tests/test_submissions.py::test_rate_limit_burst_then_recovery PASSED                                                                                               [ 79%]
tests/test_submissions.py::test_per_widget_rate_limit PASSED                                                                                                        [ 83%]
tests/test_widgets_auth.py::test_requires_auth PASSED                                                                                                               [ 87%]
tests/test_widgets_auth.py::test_crud_and_status_codes PASSED                                                                                                       [ 91%]
tests/test_widgets_auth.py::test_tenant_isolation PASSED                                                                                                            [ 95%]
tests/test_widgets_auth.py::test_login_rotates_key_and_duplicate_register PASSED                                                                                    [100%]

=========================================================================== 24 passed in 3.85s =========================================================================== 
```
Run on PostgreSQL: `TEST_DATABASE_URL=postgresql+psycopg://user:pw@host/db pytest -q` -> `24 passed`.
