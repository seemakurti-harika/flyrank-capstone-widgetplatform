"""Validate a submission's `data` against the widget's configured fields."""
from __future__ import annotations

import re
from typing import Any

from app.errors import ApiError
from app.services.schemas import EMAIL_RE

TEL_RE = re.compile(r"^[0-9+()\-.\s]{5,30}$")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def validate_data(fields: list[dict], data: dict[str, Any]) -> dict[str, str]:
    problems: list[dict] = []
    known = {f["name"]: f for f in fields}
    for k in data:
        if k not in known:
            problems.append({"field": k, "message": "unknown field"})
    cleaned: dict[str, str] = {}
    for name, f in known.items():
        raw = data.get(name)
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            if f.get("required"):
                problems.append({"field": name, "message": "required"})
            continue
        if not isinstance(raw, str):
            problems.append({"field": name, "message": "must be a string"})
            continue
        v = raw.strip()
        if _CTRL.search(v) or (f["type"] != "textarea" and ("\n" in v or "\r" in v)):
            problems.append({"field": name, "message": "contains invalid characters"})
        elif len(v) > f.get("max_length", 500):
            problems.append({"field": name, "message": f"too long (max {f.get('max_length', 500)})"})
        elif f["type"] == "email" and (len(v) > 254 or not EMAIL_RE.match(v)):
            problems.append({"field": name, "message": "invalid email address"})
        elif f["type"] == "tel" and not TEL_RE.match(v):
            problems.append({"field": name, "message": "invalid phone number"})
        else:
            cleaned[name] = v
    if problems:
        raise ApiError(422, "validation_failed", "Submission validation failed", problems)
    return cleaned
