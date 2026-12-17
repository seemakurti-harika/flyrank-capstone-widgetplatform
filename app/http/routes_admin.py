"""Authenticated, tenant-isolated management API + owner dashboard."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request, Response

from app.db import utcnow
from app.errors import ApiError
from app.http.deps import client_ip, ctx_of, current_tenant, enforce
from app.services.schemas import RegisterIn, WidgetIn, WidgetPatch

router = APIRouter(prefix="/api/v1")


# ---- auth
@router.post("/auth/register", status_code=201, tags=["auth"])
def register(body: RegisterIn, request: Request):
    c = ctx_of(request)
    enforce(c.auth_limiter, client_ip(request, c.settings.trust_proxy), "auth attempts")
    return c.accounts.register(body.email, body.password)


@router.post("/auth/login", tags=["auth"])
def login(body: RegisterIn, request: Request):
    c = ctx_of(request)
    enforce(c.auth_limiter, client_ip(request, c.settings.trust_proxy), "auth attempts")
    return c.accounts.login(body.email, body.password)


# ---- widgets
@router.post("/widgets", status_code=201, tags=["widgets"])
def create_widget(body: WidgetIn, request: Request, tenant: dict = Depends(current_tenant)):
    return ctx_of(request).widgets.create(tenant["id"], body)


@router.get("/widgets", tags=["widgets"])
def list_widgets(request: Request, tenant: dict = Depends(current_tenant)):
    return {"items": ctx_of(request).widgets.list(tenant["id"])}


@router.get("/widgets/{widget_id}", tags=["widgets"])
def get_widget(widget_id: str, request: Request, tenant: dict = Depends(current_tenant)):
    c = ctx_of(request)
    return c.widgets.present(c.widgets.get(tenant["id"], widget_id))


@router.patch("/widgets/{widget_id}", tags=["widgets"])
def update_widget(widget_id: str, body: WidgetPatch, request: Request, tenant: dict = Depends(current_tenant)):
    return ctx_of(request).widgets.update(tenant["id"], widget_id, body)


@router.delete("/widgets/{widget_id}", status_code=204, tags=["widgets"])
def delete_widget(widget_id: str, request: Request, tenant: dict = Depends(current_tenant)):
    ctx_of(request).widgets.delete(tenant["id"], widget_id)
    return Response(status_code=204)


@router.get("/widgets/{widget_id}/embed", tags=["widgets"])
def embed(widget_id: str, request: Request, tenant: dict = Depends(current_tenant)):
    c = ctx_of(request)
    c.widgets.get(tenant["id"], widget_id)
    return {"widget_id": widget_id, "snippet": c.widgets.snippet(widget_id)}


# ---- dashboard
@router.get("/dashboard/submissions", tags=["dashboard"])
def dash_submissions(request: Request, widget_id: str | None = None, limit: int = Query(50, ge=1, le=200),
                     offset: int = Query(0, ge=0), tenant: dict = Depends(current_tenant)):
    c = ctx_of(request)
    if widget_id:
        c.widgets.get(tenant["id"], widget_id)  # 404 if it isn't this tenant's widget
    items, total = c.repo.list_submissions(tenant["id"], widget_id, limit, offset)
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/dashboard/stats", tags=["dashboard"])
def dash_stats(request: Request, widget_id: str | None = None, days: int = Query(30, ge=1, le=365),
               tenant: dict = Depends(current_tenant)):
    c = ctx_of(request)
    if widget_id:
        c.widgets.get(tenant["id"], widget_id)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")
    return {"days": days, "as_of": utcnow(), **c.repo.stats(tenant["id"], widget_id, since)}
