from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from fastapi import Request

from app.config import Settings
from app.data.repo import Repo
from app.errors import ApiError
from app.faults import Faults
from app.jobs.worker import Worker
from app.ratelimit import TokenBucketLimiter
from app.services.accounts import AccountService
from app.services.submissions import SubmissionService
from app.services.widgets import WidgetService


@dataclass
class Ctx:
    settings: Settings
    repo: Repo
    faults: Faults
    accounts: AccountService
    widgets: WidgetService
    submissions: SubmissionService
    worker: Worker
    ip_limiter: TokenBucketLimiter
    read_limiter: TokenBucketLimiter
    auth_limiter: TokenBucketLimiter
    bundle_version: int
    static_files: dict  # name -> (bytes, etag)


def ctx_of(request: Request) -> Ctx:
    return request.app.state.ctx


def client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:  # exactly one trusted proxy appends the real client as the LAST entry
        xff = request.headers.get("x-forwarded-for")
        if xff:
            cand = xff.split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(cand))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


def enforce(limiter: TokenBucketLimiter, key: str, what: str) -> None:
    ok, retry = limiter.check(key)
    if not ok:
        raise ApiError(429, "rate_limited", f"Too many {what}; slow down", headers={"Retry-After": str(retry)})


def current_tenant(request: Request) -> dict:
    c = ctx_of(request)
    auth = request.headers.get("authorization", "")
    key = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key")
    return c.accounts.authenticate(key)
