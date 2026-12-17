"""Pydantic models = validation at the boundary."""
from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ORIGIN_RE = re.compile(r"^(https?://[A-Za-z0-9.-]+(:\d{1,5})?|null)$")
RESERVED_FIELD_NAMES = {"hp_website", "widget_id", "data"}


class FieldDef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    label: str = Field(min_length=1, max_length=100)
    type: Literal["text", "email", "textarea", "tel"] = "text"
    required: bool = False
    max_length: int = Field(default=500, ge=1, le=5000)


class DisplayOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: Literal["inline", "bottom-right", "center"] = "inline"
    delay_seconds: int = Field(default=0, ge=0, le=300)
    theme_color: str = Field(default="#2563eb", pattern=r"^#[0-9a-fA-F]{6}$")


class WidgetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["signup_form", "contact_form", "cta", "popover"]
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    button_text: str = Field(default="Submit", min_length=1, max_length=40)
    success_message: str = Field(default="Thanks!", min_length=1, max_length=200)
    fields: list[FieldDef] = Field(default_factory=list, max_length=10)
    display: DisplayOptions = Field(default_factory=DisplayOptions)
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    notify_email: str | None = Field(default=None, max_length=254)
    webhook_url: str | None = Field(default=None, max_length=2048)

    @field_validator("fields")
    @classmethod
    def _unique_fields(cls, v: list[FieldDef]):
        names = [f.name for f in v]
        if len(set(names)) != len(names):
            raise ValueError("field names must be unique")
        bad = RESERVED_FIELD_NAMES.intersection(names)
        if bad:
            raise ValueError(f"reserved field name(s): {sorted(bad)}")
        return v

    @field_validator("allowed_origins")
    @classmethod
    def _origins(cls, v: list[str]):
        for o in v:
            if not ORIGIN_RE.match(o):
                raise ValueError(f"invalid origin {o!r}; use e.g. https://example.com or http://localhost:5500")
        return v

    @field_validator("notify_email")
    @classmethod
    def _email(cls, v: str | None):
        if v is not None and not EMAIL_RE.match(v):
            raise ValueError("invalid email address")
        return v

    @field_validator("webhook_url")
    @classmethod
    def _webhook(cls, v: str | None):
        if v is None:
            return v
        u = urlparse(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("webhook_url must be an http(s) URL")
        return v

    @model_validator(mode="after")
    def _form_needs_fields(self):
        if self.type in ("signup_form", "contact_form") and not self.fields:
            raise ValueError(f"{self.type} requires at least one field")
        return self


class WidgetPatch(BaseModel):
    """Partial update: only provided keys change; the merged result is re-validated as a full WidgetIn."""
    model_config = ConfigDict(extra="forbid")
    type: str | None = None
    title: str | None = None
    description: str | None = None
    button_text: str | None = None
    success_message: str | None = None
    fields: list[dict[str, Any]] | None = None
    display: dict[str, Any] | None = None
    allowed_origins: list[str] | None = None
    notify_email: str | None = None
    webhook_url: str | None = None


class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("email")
    @classmethod
    def _e(cls, v: str):
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email address")
        return v


class SubmissionIn(BaseModel):
    """Envelope of the public submission body. Per-widget field rules are applied afterwards."""
    model_config = ConfigDict(extra="forbid")
    widget_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    data: dict[str, Any] = Field(default_factory=dict, max_length=50)
    hp_website: str | None = Field(default=None, max_length=1000)  # honeypot
    page_url: str | None = Field(default=None, max_length=2048)
