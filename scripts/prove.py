"""Runs every acceptance probe against a LIVE server and prints a transcript (paste it into EVIDENCE.md).
Usage: python -m scripts.prove [base_url]     (needs the seed step + ENABLE_FAULT_INJECTION=true)"""
from __future__ import annotations

import json
import os
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else os.getenv("BASE_URL", "http://localhost:8000")).rstrip("/")
ADMIN = {"X-Admin-Token": os.getenv("ADMIN_TOKEN", "dev-admin-token")}
A = {"Authorization": "Bearer fw_demo_key_tenant_a"}
B = {"Authorization": "Bearer fw_demo_key_tenant_b"}
ORIGIN = {"Origin": "http://localhost:5500"}  # the second-origin "customer site"
c = httpx.Client(base_url=BASE, timeout=10)
failures: list[str] = []
_ip = iter(range(1, 250))


def ip() -> dict:  # a fresh visitor IP per call (honoured because the demo compose sets TRUST_PROXY=true)
    return {"X-Forwarded-For": f"203.0.113.{next(_ip)}"}


def show(title: str) -> None:
    print(f"\n=== {title} ===")


def line(r: httpx.Response, note: str = "") -> None:
    body = r.text if len(r.text) < 300 else r.text[:300] + "..."
    print(f"  -> {r.status_code} {body.strip()} {note}")


def check(cond: bool, msg: str) -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}")
    if not cond:
        failures.append(msg)


def sub(data=None, **kw):
    body = {"widget_id": "demo-signup", "data": data if data is not None else {"name": "Ada", "email": "ada@example.com"}}
    body.update(kw.pop("body_extra", {}))
    return c.post("/submissions", json=body, headers={**ORIGIN, **ip(), **kw.pop("headers", {})})


def total() -> int:
    return c.get("/api/v1/dashboard/submissions?widget_id=demo-signup&limit=1", headers=A).json()["total"]


def main() -> int:
    c.post("/admin/faults", json={"geo_a_down": False, "geo_b_down": False, "notifier_down": False}, headers=ADMIN)

    show("Auth: requests without valid auth are rejected")
    r = c.get("/api/v1/widgets"); line(r); check(r.status_code == 401, "no key -> 401")
    r = c.get("/api/v1/widgets", headers={"Authorization": "Bearer wrong"}); check(r.status_code == 401, "bad key -> 401")

    show("Embed snippet + widget CRUD")
    r = c.post("/api/v1/widgets", headers=A, json={"type": "contact_form", "title": "Proof widget",
               "fields": [{"name": "email", "label": "Email", "type": "email", "required": True}]}); line(r)
    wid = r.json()["id"]; check(r.status_code == 201 and "embed_snippet" in r.json(), "create -> 201 with embed_snippet")
    r = c.patch(f"/api/v1/widgets/{wid}", headers=A, json={"title": "Renamed"}); check(r.status_code == 200, "update -> 200")
    r = c.delete(f"/api/v1/widgets/{wid}", headers=A); check(r.status_code == 204, "delete -> 204")

    show("Multi-tenant isolation (tenant B vs tenant A's widget 'demo-signup')")
    for method, path in (("GET", "/api/v1/widgets/demo-signup"), ("PATCH", "/api/v1/widgets/demo-signup"),
                         ("DELETE", "/api/v1/widgets/demo-signup"), ("GET", "/api/v1/dashboard/submissions?widget_id=demo-signup")):
        r = c.request(method, path, headers=B, json={"title": "hijack"} if method == "PATCH" else None)
        check(r.status_code == 404, f"B {method} {path} -> 404")
    r = c.get("/api/v1/widgets", headers=B); check("demo-signup" not in r.text, "B's widget list does not contain A's widget")

    show("Widget delivery: cache headers, versioned bundle, CORS")
    r = c.get("/widgets/demo-signup/config", headers=ORIGIN); line(r)
    print("  Cache-Control:", r.headers.get("cache-control"), "| ETag:", r.headers.get("etag"), "| ACAO:", r.headers.get("access-control-allow-origin"), "| bytes:", len(r.content))
    check("max-age" in r.headers["cache-control"], "config has Cache-Control max-age")
    r2 = c.get("/widgets/demo-signup/config", headers={"If-None-Match": r.headers["etag"]}); check(r2.status_code == 304, "conditional GET -> 304")
    r = c.get("/widget.js?id=demo-signup"); print("  loader Cache-Control:", r.headers["cache-control"]); print("  loader:", r.text[:160], "...")
    r = c.get("/static/widget.v1.js"); print("  bundle Cache-Control:", r.headers["cache-control"])
    check("immutable" in r.headers["cache-control"], "versioned bundle is immutable")
    r = c.options("/submissions", headers={**ORIGIN, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,idempotency-key"})
    print("  preflight:", r.status_code, {k: v for k, v in r.headers.items() if k.startswith("access-control")})
    check(r.status_code == 204 and r.headers.get("access-control-allow-origin") == "*", "preflight OPTIONS handled")

    show("PROBE 1: valid cross-origin submission -> stored, 2xx, visible in dashboard")
    before = total(); r = sub(); line(r)
    check(r.status_code == 201 and r.headers.get("access-control-allow-origin") == "*", "POST 201 with CORS header")
    check(total() == before + 1, "dashboard total increased by 1")
    row = c.get("/api/v1/dashboard/submissions?widget_id=demo-signup&limit=1", headers=A).json()["items"][0]; print("  latest row:", json.dumps(row))

    show("PROBE 2: malformed + oversized payloads -> clean 4xx JSON, never 500")
    r = c.post("/submissions", content=b"{oops", headers={"Content-Type": "application/json", **ip()}); line(r); check(r.status_code == 400, "malformed JSON -> 400")
    r = sub({"name": "", "email": "nope"}); line(r); check(r.status_code == 422, "invalid fields -> 422")
    r = c.post("/submissions", content=json.dumps({"widget_id": "demo-signup", "data": {"name": "x" * 200_000}}),
               headers={"Content-Type": "application/json", **ip()}); line(r); check(r.status_code == 413, "oversized -> 413")

    show("PROBE 3: burst -> 429s, service stays up, normal request succeeds right after")
    time.sleep(1.5); burst_ip = ip(); codes = []
    for _ in range(40):
        codes.append(c.post("/submissions", json={"widget_id": "demo-signup", "data": {"name": "Flood", "email": "f@x.co"}}, headers={**ORIGIN, **burst_ip}))
    summary = {}
    for r in codes: summary[r.status_code] = summary.get(r.status_code, 0) + 1
    print("  status codes over 40 rapid requests from one IP:", summary, "| Retry-After:", next((r.headers.get("retry-after") for r in codes if r.status_code == 429), None))
    check(429 in summary, "429s appeared")
    r = sub(); check(r.status_code == 201, "a normal visitor right after the burst succeeds (201)")
    time.sleep(1.5); r = c.post("/submissions", json={"widget_id": "demo-signup", "data": {"name": "Back", "email": "b@x.co"}}, headers={**ORIGIN, **burst_ip})
    check(r.status_code == 201, "the flooding IP is served again after the bucket refills")

    show("PROBE 4: geo fallback chain")
    c.post("/admin/faults", json={"geo_a_down": True}, headers=ADMIN)
    r = sub(); row = c.get("/api/v1/dashboard/submissions?widget_id=demo-signup&limit=1", headers=A).json()["items"][0]
    line(r); print("  row:", row["country"], row["city"], "via", row["geo_provider"]); check(r.status_code == 201 and row["geo_provider"] == "mock-b", "provider A down -> provider B enriched")
    c.post("/admin/faults", json={"geo_b_down": True}, headers=ADMIN)
    r = sub(); row = c.get("/api/v1/dashboard/submissions?widget_id=demo-signup&limit=1", headers=A).json()["items"][0]
    line(r); print("  row:", row["country"], row["geo_provider"]); check(r.status_code == 201 and row["country"] is None, "both down -> stored without geo")
    c.post("/admin/faults", json={"geo_a_down": False, "geo_b_down": False}, headers=ADMIN)

    show("PROBE 5: failing email/webhook side effect does not block the submission")
    c.post("/admin/faults", json={"notifier_down": True}, headers=ADMIN)
    before = total(); r = sub(); line(r)
    check(r.status_code == 201 and total() == before + 1, "submission 201 and stored while notifier is down")
    time.sleep(1.5)  # keep the outage up long enough for the background worker to attempt (and fail) the email job
    c.post("/admin/faults", json={"notifier_down": False}, headers=ADMIN)
    print("  (the worker retries the failed email job with backoff; see server log: 'job ... failed (attempt 1/5), retry in 2.0s')")

    show("PROBE 6: honeypot")
    before = total(); r = sub(body_extra={"hp_website": "http://buy-pills.example"}); line(r)
    check(r.status_code in (200, 201, 400, 422) and total() == before, "honeypot submission not stored")

    show("Idempotency: retried submission is stored once")
    k = {"Idempotency-Key": f"proof-{int(time.time())}"}; before = total()
    r1, r2 = sub(headers=k), sub(headers=k); line(r1); line(r2)
    check(r1.status_code == 201 and r2.status_code == 200 and total() == before + 1, "same key twice -> one row")

    show("Dashboard stats")
    r = c.get("/api/v1/dashboard/stats", headers=A); print(" ", json.dumps(r.json())[:600]); check(r.status_code == 200 and r.json()["total"] > 0, "stats endpoint works")

    print("\nRESULT:", "ALL CHECKS PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
