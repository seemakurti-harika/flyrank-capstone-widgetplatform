from __future__ import annotations

import secrets

from pydantic import ValidationError

from app.config import Settings
from app.data.repo import Repo
from app.db import utcnow
from app.errors import ApiError, validation_error
from app.services.schemas import WidgetIn, WidgetPatch


class WidgetService:
    def __init__(self, repo: Repo, settings: Settings):
        self.repo, self.settings = repo, settings

    def snippet(self, widget_id: str) -> str:
        return f'<script src="{self.settings.public_base_url}/widget.js?id={widget_id}"></script>'

    def present(self, w: dict) -> dict:
        out = {k: w[k] for k in ("id", "type", "title", "description", "button_text", "success_message", "fields",
                                 "display", "allowed_origins", "notify_email", "webhook_url", "created_at", "updated_at")}
        out["embed_snippet"] = self.snippet(w["id"])
        return out

    def create(self, tenant_id: str, body: WidgetIn, widget_id: str | None = None) -> dict:
        now = utcnow()
        w = {"id": widget_id or secrets.token_hex(6), "tenant_id": tenant_id, **body.model_dump(), "created_at": now, "updated_at": now}
        self.repo.insert_widget(w)
        return self.present(w)

    def get(self, tenant_id: str, widget_id: str) -> dict:
        w = self.repo.get_widget(widget_id, tenant_id)  # tenant-scoped: other tenants' ids look like 404
        if not w:
            raise ApiError(404, "not_found", "Widget not found")
        return w

    def list(self, tenant_id: str) -> list[dict]:
        return [self.present(w) for w in self.repo.list_widgets(tenant_id)]

    def update(self, tenant_id: str, widget_id: str, patch: WidgetPatch) -> dict:
        current = self.get(tenant_id, widget_id)
        merged = {k: current[k] for k in WidgetIn.model_fields}
        merged.update(patch.model_dump(exclude_unset=True))
        try:
            valid = WidgetIn.model_validate(merged)
        except ValidationError as e:
            raise validation_error(e)
        values = valid.model_dump()
        self.repo.update_widget(widget_id, tenant_id, values, utcnow())
        return self.present(self.get(tenant_id, widget_id))

    def delete(self, tenant_id: str, widget_id: str) -> None:
        if not self.repo.delete_widget(widget_id, tenant_id):
            raise ApiError(404, "not_found", "Widget not found")
