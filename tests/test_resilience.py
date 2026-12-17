import logging

from tests.conftest import ADMIN, make_widget, register, submit


def last(c, h):
    return c.get("/api/v1/dashboard/submissions", headers=h).json()["items"][0]


def test_geo_fallback_chain(client):
    h = register(client, "a@x.com")
    wid = make_widget(client, h)["id"]
    assert submit(client, wid).status_code == 201
    a = last(client, h)
    assert a["geo_provider"] == "mock-a" and a["country"] == "United States"

    assert client.post("/admin/faults", json={"geo_a_down": True}, headers=ADMIN).json()["geo_a_down"] is True
    assert submit(client, wid).status_code == 201
    b = last(client, h)
    assert b["geo_provider"] == "mock-b" and b["country"] == "Germany"  # provider B answered

    client.post("/admin/faults", json={"geo_b_down": True}, headers=ADMIN)
    r = submit(client, wid)
    assert r.status_code == 201  # degrade, never fail
    n = last(client, h)
    assert n["country"] is None and n["geo_provider"] is None
    assert client.get("/api/v1/dashboard/submissions", headers=h).json()["total"] == 3


def test_geo_provider_raising_unexpectedly_still_stores(make_client):
    c = make_client()
    class Boom:
        name = "boom"
        def lookup(self, ip, t): raise RuntimeError("kaboom")
    c.app.state.ctx.submissions.geo.slots = [("geo_a_down", Boom()), ("geo_b_down", Boom())]
    h = register(c, "a@x.com")
    assert submit(c, make_widget(c, h)["id"]).status_code == 201


def test_fault_endpoint_hidden_without_token(client):
    assert client.post("/admin/faults", json={"geo_a_down": True}).status_code == 404
    assert client.post("/admin/faults", json={"geo_a_down": True}, headers={"X-Admin-Token": "bad"}).status_code == 404


def test_failing_side_effect_does_not_block_submission_and_is_retried(make_client, caplog):
    c = make_client(job_max_attempts=3)
    h = register(c, "a@x.com")
    wid = make_widget(c, h, notify_email="owner@example.com")["id"]
    c.post("/admin/faults", json={"notifier_down": True}, headers=ADMIN)
    r = submit(c, wid)
    assert r.status_code == 201
    assert c.get("/api/v1/dashboard/submissions", headers=h).json()["total"] == 1  # stored despite the outage

    with caplog.at_level(logging.WARNING):
        c.app.state.ctx.worker.run_once()
    jobs = c.app.state.ctx.repo.list_jobs()
    assert len(jobs) == 1 and jobs[0]["status"] == "dead" and jobs[0]["attempts"] == 3
    assert "ALERT: job" in caplog.text  # failure alert after retries are exhausted


def test_job_recovers_when_dependency_returns(make_client, caplog):
    c = make_client(job_backoff_base=1000.0)  # long backoff: first failure parks the job
    h = register(c, "a@x.com")
    wid = make_widget(c, h, notify_email="owner@example.com")["id"]
    c.post("/admin/faults", json={"notifier_down": True}, headers=ADMIN)
    submit(c, wid)
    ctx = c.app.state.ctx
    ctx.worker.run_once()
    j = ctx.repo.list_jobs()[0]
    assert j["status"] == "pending" and j["attempts"] == 1 and "simulated" in j["last_error"]
    c.post("/admin/faults", json={"notifier_down": False}, headers=ADMIN)
    ctx.repo.finish_job(j["id"], "pending", "2000-01-01T00:00:00.000+00:00", run_at="2000-01-01T00:00:00.000+00:00")
    with caplog.at_level(logging.INFO):
        ctx.worker.run_once()
    assert ctx.repo.list_jobs()[0]["status"] == "done"
    assert "EMAIL (console)" in caplog.text


def test_enqueue_failure_does_not_break_submission(make_client):
    c = make_client()
    h = register(c, "a@x.com")
    wid = make_widget(c, h, notify_email="o@x.com")["id"]
    def broken(*a, **k): raise RuntimeError("queue down")
    c.app.state.ctx.repo.enqueue_job = broken
    assert submit(c, wid).status_code == 201


def test_dashboard_stats(client):
    h = register(client, "a@x.com")
    w1, w2 = make_widget(client, h)["id"], make_widget(client, h)["id"]
    for _ in range(3): submit(client, w1)
    client.post("/admin/faults", json={"geo_a_down": True}, headers=ADMIN)
    submit(client, w2)
    s = client.get("/api/v1/dashboard/stats", headers=h).json()
    assert s["total"] == 4
    assert {p["widget_id"]: p["count"] for p in s["per_widget"]} == {w1: 3, w2: 1}
    assert {g["country"]: g["count"] for g in s["geo"]} == {"United States": 3, "Germany": 1}
    assert sum(d["count"] for d in s["over_time"]) == 4
    assert client.get("/api/v1/dashboard/stats?days=0", headers=h).status_code == 422
