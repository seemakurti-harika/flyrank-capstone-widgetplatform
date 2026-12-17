"""Public surface: loader script, versioned bundle, widget config, submissions. Plus proof-only fault injection."""
from __future__ import annotations

import hashlib
import json
import re

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from app.errors import ApiError, validation_error
from app.http.deps import client_ip, ctx_of, enforce
from app.security import safe_equal
from app.services.schemas import SubmissionIn

router = APIRouter()
IDEM_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")
JS = "application/javascript; charset=utf-8"


def _etag_response(request: Request, body: bytes, media_type: str, cache_control: str) -> Response:
    etag = '"' + hashlib.sha1(body).hexdigest()[:16] + '"'
    headers = {"Cache-Control": cache_control, "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type=media_type, headers=headers)


@router.get("/widget.js", include_in_schema=False)
def loader(request: Request):
    """The one-line embed target. Tiny and short-lived: it points at the current immutable bundle version."""
    c = ctx_of(request)
    js = ('(function(){var s=document.currentScript;if(!s)return;var u=new URL(s.src);var id=u.searchParams.get("id");'
          'if(!id)return;var b=document.createElement("script");'
          f'b.src=u.origin+"/static/widget.v{c.bundle_version}.js";b.async=true;'
          'b.setAttribute("data-widget-id",id);b.setAttribute("data-api",u.origin);document.head.appendChild(b);})();')
    return _etag_response(request, js.encode(), JS, "public, max-age=300")


@router.get("/static/{name}", include_in_schema=False)
def static_bundle(name: str, request: Request):
    """Versioned bundle: the URL changes with every release, so it is cacheable forever."""
    f = ctx_of(request).static_files.get(name)
    if not f:
        raise ApiError(404, "not_found", "Not found")
    body, etag = f
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "public, max-age=31536000, immutable"})
    return Response(content=body, media_type=JS, headers={"Cache-Control": "public, max-age=31536000, immutable", "ETag": etag})


@router.get("/widgets/{widget_id}/config", tags=["public"])
def widget_config(widget_id: str, request: Request):
    c = ctx_of(request)
    enforce(c.read_limiter, client_ip(request, c.settings.trust_proxy), "requests")
    w = c.repo.get_widget_public(widget_id)
    if not w:
        resp = JSONResponse({"error": {"code": "not_found", "message": "Widget not found"}}, status_code=404)
        resp.headers["Cache-Control"] = "public, max-age=30"
        return resp
    payload = {k: w[k] for k in ("id", "type", "title", "description", "button_text", "success_message", "fields", "display")}
    payload["v"] = w["updated_at"]
    body = json.dumps(payload, separators=(",", ":")).encode()  # small + no owner-private fields (email, webhook, tenant)
    return _etag_response(request, body, "application/json", "public, max-age=60, stale-while-revalidate=300")


async def _read_capped(request: Request, limit: int) -> bytes:
    """Chunked uploads have no Content-Length, so cap while streaming."""
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise ApiError(413, "payload_too_large", f"Body exceeds {limit} bytes")
    return bytes(buf)


@router.post("/submissions", status_code=201, tags=["public"])
async def create_submission(request: Request):
    c = ctx_of(request)
    ip = client_ip(request, c.settings.trust_proxy)
    enforce(c.ip_limiter, ip, "requests")  # cheapest check first: a flood never reaches parsing or the DB

    if not request.headers.get("content-type", "").lower().startswith("application/json"):
        raise ApiError(415, "unsupported_media_type", "Content-Type must be application/json")
    raw = await _read_capped(request, c.settings.max_body_bytes)
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        raise ApiError(400, "invalid_json", "Request body is not valid JSON")
    try:
        body = SubmissionIn.model_validate(payload)
    except ValidationError as e:
        raise validation_error(e)

    idem = request.headers.get("idempotency-key")
    if idem is not None and not IDEM_RE.match(idem):
        raise ApiError(400, "bad_request", "Idempotency-Key must be 8-128 chars of [A-Za-z0-9_.:-]")

    result, created = await run_in_threadpool(c.submissions.handle, body, ip, request.headers.get("origin"), idem)
    return JSONResponse(result, status_code=201 if created else 200)


# ---- fault injection: lets reviewers "take down" geo providers / the notifier deterministically
@router.api_route("/admin/faults", methods=["GET", "POST"], include_in_schema=False)
async def faults(request: Request):
    c = ctx_of(request)
    token = request.headers.get("x-admin-token", "")
    if not (c.settings.enable_fault_injection and c.settings.admin_token and safe_equal(token, c.settings.admin_token)):
        raise ApiError(404, "not_found", "Not found")
    if request.method == "POST":
        try:
            body = json.loads(await request.body() or b"{}")
            if not isinstance(body, dict) or any(not isinstance(v, bool) for v in body.values()):
                raise ValueError
        except ValueError:
            raise ApiError(400, "bad_request", "Body must be a JSON object of booleans, e.g. {\"geo_a_down\": true}")
        unknown = set(body) - {"geo_a_down", "geo_b_down", "notifier_down"}
        if unknown:
            raise ApiError(400, "bad_request", f"Unknown fault(s): {sorted(unknown)}")
        return c.faults.set(**body)
    return c.faults.snapshot()


@router.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}
