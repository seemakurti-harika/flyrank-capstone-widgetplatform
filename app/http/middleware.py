"""CORS for the public surface + request-size guard.

Public endpoints (called from browsers on arbitrary sites) get permissive CORS and preflight handling.
The authenticated admin/dashboard API deliberately gets NO CORS headers: browsers on other sites cannot call it."""
from __future__ import annotations

import re

from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.errors import error_body

PUBLIC_RE = re.compile(r"^/(submissions|widget\.js|static/[^/]+|widgets/[^/]+/config)$")


class PublicSurfaceMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, public_max_body: int, admin_max_body: int):
        super().__init__(app)
        self.public_max, self.admin_max = public_max_body, admin_max_body

    @staticmethod
    def _cors(resp: Response) -> Response:
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Expose-Headers"] = "Retry-After, ETag"
        return resp

    async def dispatch(self, request: Request, call_next):
        public = bool(PUBLIC_RE.match(request.url.path))
        if public and request.method == "OPTIONS":  # preflight
            resp = Response(status_code=204)
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Idempotency-Key, If-None-Match"
            resp.headers["Access-Control-Max-Age"] = "86400"
            return self._cors(resp)

        early: Response | None = None
        cl = request.headers.get("content-length")
        if cl is not None:
            limit = self.public_max if public else self.admin_max
            if not cl.isdigit():
                early = JSONResponse(error_body("bad_request", "Invalid Content-Length"), status_code=400)
            elif int(cl) > limit:
                early = JSONResponse(error_body("payload_too_large", f"Body exceeds {limit} bytes"), status_code=413)
        resp = early or await call_next(request)
        return self._cors(resp) if public else resp
