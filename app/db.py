"""Engine creation and a tiny SQL-file migration runner."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url

log = logging.getLogger("db")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def utc_in(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="milliseconds")


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        db = make_url(url).database
        if db and db != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(db)), exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _rec):  # enforce FKs / cascade deletes on SQLite
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return engine
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=10)


def migrate(engine: Engine, directory: Path) -> list[str]:
    """Apply every migrations/*.sql file not yet recorded in schema_migrations."""
    applied_now: list[str] = []
    with engine.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"))
    with engine.connect() as c:
        done = {r[0] for r in c.execute(text("SELECT name FROM schema_migrations"))}
    for path in sorted(directory.glob("*.sql")):
        if path.name in done:
            continue
        lines = [ln for ln in path.read_text().splitlines() if not ln.strip().startswith("--")]
        statements = [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
        with engine.begin() as c:
            for stmt in statements:
                c.execute(text(stmt))
            c.execute(text("INSERT INTO schema_migrations (name, applied_at) VALUES (:n, :t)"), {"n": path.name, "t": utcnow()})
        applied_now.append(path.name)
        log.info("applied migration %s", path.name)
    return applied_now
