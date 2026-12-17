"""Data layer. Pure SQL, no business rules. Every tenant-owned query takes tenant_id."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

WIDGET_COLUMNS = {"type", "title", "description", "button_text", "success_message", "fields", "display",
                  "allowed_origins", "notify_email", "webhook_url"}
_JSON_COLS = ("fields", "display", "allowed_origins")


def _widget(row: dict | None) -> dict | None:
    if row is None:
        return None
    for c in _JSON_COLS:
        row[c] = json.loads(row[c])
    return row


def _submission(row: dict) -> dict:
    row["data"] = json.loads(row["data"])
    return row


class Repo:
    def __init__(self, engine: Engine):
        self.engine = engine

    # -- helpers
    def _one(self, sql: str, **p) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(text(sql), p).mappings().first()
            return dict(r) if r else None

    def _all(self, sql: str, **p) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(text(sql), p).mappings().all()]

    def _exec(self, sql: str, **p) -> int:
        with self.engine.begin() as c:
            return c.execute(text(sql), p).rowcount

    # -- tenants
    def create_tenant(self, id: str, email: str, password_hash: str, api_key_hash: str, now: str) -> None:
        self._exec("INSERT INTO tenants (id, email, password_hash, api_key_hash, created_at) VALUES (:id,:email,:ph,:kh,:now)",
                   id=id, email=email, ph=password_hash, kh=api_key_hash, now=now)

    def tenant_by_key_hash(self, key_hash: str) -> dict | None:
        return self._one("SELECT id, email FROM tenants WHERE api_key_hash=:h", h=key_hash)

    def tenant_by_email(self, email: str) -> dict | None:
        return self._one("SELECT * FROM tenants WHERE email=:e", e=email)

    def set_api_key(self, tenant_id: str, key_hash: str) -> None:
        self._exec("UPDATE tenants SET api_key_hash=:h WHERE id=:id", h=key_hash, id=tenant_id)

    # -- widgets
    def insert_widget(self, w: dict) -> None:
        self._exec(
            """INSERT INTO widgets (id, tenant_id, type, title, description, button_text, success_message, fields, display,
               allowed_origins, notify_email, webhook_url, created_at, updated_at)
               VALUES (:id,:tenant_id,:type,:title,:description,:button_text,:success_message,:fields,:display,
               :allowed_origins,:notify_email,:webhook_url,:created_at,:updated_at)""",
            **{**w, **{c: json.dumps(w[c], separators=(",", ":")) for c in _JSON_COLS}})

    def get_widget(self, widget_id: str, tenant_id: str) -> dict | None:
        return _widget(self._one("SELECT * FROM widgets WHERE id=:id AND tenant_id=:t", id=widget_id, t=tenant_id))

    def get_widget_public(self, widget_id: str) -> dict | None:
        return _widget(self._one("SELECT * FROM widgets WHERE id=:id", id=widget_id))

    def list_widgets(self, tenant_id: str) -> list[dict]:
        return [_widget(r) for r in self._all("SELECT * FROM widgets WHERE tenant_id=:t ORDER BY created_at DESC", t=tenant_id)]

    def update_widget(self, widget_id: str, tenant_id: str, values: dict, now: str) -> bool:
        cols = [c for c in values if c in WIDGET_COLUMNS]  # whitelist: column names never come from the client
        if not cols:
            return False
        params: dict[str, Any] = {c: (json.dumps(values[c], separators=(",", ":")) if c in _JSON_COLS else values[c]) for c in cols}
        sets = ", ".join(f"{c}=:{c}" for c in cols)
        return self._exec(f"UPDATE widgets SET {sets}, updated_at=:now WHERE id=:id AND tenant_id=:t",
                          **params, now=now, id=widget_id, t=tenant_id) == 1

    def delete_widget(self, widget_id: str, tenant_id: str) -> bool:
        return self._exec("DELETE FROM widgets WHERE id=:id AND tenant_id=:t", id=widget_id, t=tenant_id) == 1

    # -- submissions
    def insert_submission(self, s: dict) -> None:
        """Raises sqlalchemy.exc.IntegrityError on duplicate (widget_id, idempotency_key)."""
        self._exec(
            """INSERT INTO submissions (id, widget_id, tenant_id, data, ip, country, country_code, city, geo_provider,
               page_url, idempotency_key, created_at)
               VALUES (:id,:widget_id,:tenant_id,:data,:ip,:country,:country_code,:city,:geo_provider,:page_url,:idempotency_key,:created_at)""",
            **{**s, "data": json.dumps(s["data"], separators=(",", ":"))})

    def submission_by_idem(self, widget_id: str, key: str) -> dict | None:
        return self._one("SELECT id FROM submissions WHERE widget_id=:w AND idempotency_key=:k", w=widget_id, k=key)

    def submission_by_id(self, submission_id: str) -> dict | None:  # internal (jobs) - not exposed over HTTP
        r = self._one("SELECT * FROM submissions WHERE id=:id", id=submission_id)
        return _submission(r) if r else None

    def list_submissions(self, tenant_id: str, widget_id: str | None, limit: int, offset: int) -> tuple[list[dict], int]:
        where, p = "tenant_id=:t", {"t": tenant_id}
        if widget_id:
            where, p["w"] = where + " AND widget_id=:w", widget_id
        total = self._one(f"SELECT COUNT(*) AS n FROM submissions WHERE {where}", **p)["n"]
        rows = self._all(
            f"""SELECT id, widget_id, data, ip, country, country_code, city, geo_provider, page_url, created_at
                FROM submissions WHERE {where} ORDER BY created_at DESC, id LIMIT :limit OFFSET :offset""",
            **p, limit=limit, offset=offset)
        return [_submission(r) for r in rows], total

    def stats(self, tenant_id: str, widget_id: str | None, since: str) -> dict:
        where, p = "tenant_id=:t", {"t": tenant_id}
        if widget_id:
            where, p["w"] = where + " AND widget_id=:w", widget_id
        total = self._one(f"SELECT COUNT(*) AS n FROM submissions WHERE {where}", **p)["n"]
        wf = " AND w.id=:w" if widget_id else ""
        per_widget = self._all(
            f"""SELECT w.id AS widget_id, w.title AS title, COUNT(s.id) AS count
                FROM widgets w LEFT JOIN submissions s ON s.widget_id = w.id
                WHERE w.tenant_id=:t{wf} GROUP BY w.id, w.title ORDER BY count DESC, w.id""", **p)
        over_time = self._all(
            f"""SELECT substr(created_at,1,10) AS date, COUNT(*) AS count FROM submissions
                WHERE {where} AND created_at >= :since GROUP BY substr(created_at,1,10) ORDER BY date""", **p, since=since)
        geo = self._all(
            f"""SELECT COALESCE(country,'Unknown') AS country, COUNT(*) AS count FROM submissions
                WHERE {where} GROUP BY COALESCE(country,'Unknown') ORDER BY count DESC, country LIMIT 20""", **p)
        return {"total": total, "per_widget": per_widget, "over_time": over_time, "geo": geo}

    # -- jobs (DB-backed queue)
    def enqueue_job(self, id: str, kind: str, payload: dict, max_attempts: int, now: str) -> None:
        self._exec("""INSERT INTO jobs (id, kind, payload, status, attempts, max_attempts, run_at, created_at, updated_at)
                      VALUES (:id,:k,:p,'pending',0,:m,:now,:now,:now)""",
                   id=id, k=kind, p=json.dumps(payload), m=max_attempts, now=now)

    def claim_job(self, now: str) -> dict | None:
        cand = self._one("SELECT id FROM jobs WHERE status='pending' AND run_at<=:now ORDER BY run_at LIMIT 1", now=now)
        if not cand:
            return None
        if self._exec("UPDATE jobs SET status='running', attempts=attempts+1, updated_at=:now WHERE id=:id AND status='pending'",
                      id=cand["id"], now=now) != 1:
            return None  # another worker won the race
        job = self._one("SELECT * FROM jobs WHERE id=:id", id=cand["id"])
        job["payload"] = json.loads(job["payload"])
        return job

    def finish_job(self, job_id: str, status: str, now: str, error: str | None = None, run_at: str | None = None) -> None:
        self._exec("UPDATE jobs SET status=:s, last_error=:e, run_at=COALESCE(:r, run_at), updated_at=:now WHERE id=:id",
                   s=status, e=error, r=run_at, now=now, id=job_id)

    def requeue_running(self, now: str) -> int:
        return self._exec("UPDATE jobs SET status='pending', updated_at=:now WHERE status='running'", now=now)

    def list_jobs(self, status: str | None = None) -> list[dict]:
        if status:
            return self._all("SELECT * FROM jobs WHERE status=:s ORDER BY created_at", s=status)
        return self._all("SELECT * FROM jobs ORDER BY created_at")
