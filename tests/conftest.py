import os

import pytest
from sqlalchemy import create_engine, text
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ADMIN = {"X-Admin-Token": "adm"}
FORM = {"type": "signup_form", "title": "Join", "button_text": "Go",
        "fields": [{"name": "name", "label": "Name", "required": True},
                   {"name": "email", "label": "Email", "type": "email", "required": True}]}


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def _make(**over):
        url = os.getenv("TEST_DATABASE_URL")  # e.g. postgresql+psycopg://... to run the suite on Postgres
        if url:
            eng = create_engine(url)
            with eng.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE"))
                conn.execute(text("CREATE SCHEMA public"))
            eng.dispose()
        base = dict(database_url=url or f"sqlite:///{tmp_path}/t.db", run_worker=False, trust_proxy=True,
                    enable_fault_injection=True, admin_token="adm", geo_mode="mock", job_backoff_base=0.0,
                    ip_rate_capacity=1000, widget_rate_capacity=1000)
        base.update(over)
        c = TestClient(create_app(Settings(**base)))
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


def register(client, email):
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['api_key']}"}


def make_widget(client, headers, **over):
    r = client.post("/api/v1/widgets", json={**FORM, **over}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def submit(client, wid, data=None, ip="9.9.9.9", headers=None, **extra):
    h = {"X-Forwarded-For": ip, "Origin": "http://localhost:5500"}
    h.update(headers or {})
    body = {"widget_id": wid, "data": data if data is not None else {"name": "Ada", "email": "ada@example.com"}, **extra}
    return client.post("/submissions", json=body, headers=h)
