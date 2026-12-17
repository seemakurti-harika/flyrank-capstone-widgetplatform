import json

import pytest

from tests.conftest import make_widget, register, submit


@pytest.fixture
def setup(client):
    h = register(client, "a@x.com")
    return client, h, make_widget(client, h)["id"]


def test_valid_submission_stored_and_visible(setup):
    c, h, wid = setup
    r = submit(c, wid)
    assert r.status_code == 201 and r.json()["status"] == "received"
    items = c.get("/api/v1/dashboard/submissions", headers=h).json()["items"]
    assert len(items) == 1 and items[0]["data"] == {"name": "Ada", "email": "ada@example.com"}


def test_malformed_payloads_are_4xx_json_never_500(setup):
    c, _, wid = setup
    J = {"Content-Type": "application/json"}
    cases = [
        (b"{not json", J, 400),
        (b"", J, 400),
        (b"[1,2,3]", J, 422),
        (b'{"widget_id": 5}', J, 422),
        (json.dumps({"widget_id": wid, "data": "str"}).encode(), J, 422),
        (json.dumps({"widget_id": wid, "data": {"name": "A", "email": "not-an-email"}}).encode(), J, 422),
        (json.dumps({"widget_id": wid, "data": {"name": "A", "email": "a@b.co", "extra": "x"}}).encode(), J, 422),
        (json.dumps({"widget_id": wid, "data": {"name": ["x"], "email": "a@b.co"}}).encode(), J, 422),
        (json.dumps({"widget_id": wid, "data": {"email": "a@b.co"}}).encode(), J, 422),  # required name missing
        (json.dumps({"widget_id": "nope", "data": {}}).encode(), J, 404),
        (b"{}", {"Content-Type": "text/plain"}, 415),
        (b"[" * 10000, J, 400),  # deeply nested (under the size cap)
    ]
    for body, headers, expected in cases:
        r = c.post("/submissions", content=body, headers={**headers, "X-Forwarded-For": "1.2.3.4"})
        assert r.status_code == expected, (body[:40], r.status_code, r.text)
        assert "error" in r.json() and r.json()["error"]["message"]


def test_oversized_payload_413(setup):
    c, _, wid = setup
    big = json.dumps({"widget_id": wid, "data": {"name": "x" * 100_000}})
    r = c.post("/submissions", content=big, headers={"Content-Type": "application/json", "X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"

    def chunks():  # chunked upload: no Content-Length header at all
        for _ in range(100):
            yield b"x" * 1000

    r = c.post("/submissions", content=chunks(), headers={"Content-Type": "application/json", "X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 413


def test_field_too_long_is_422(setup):
    c, _, wid = setup
    assert submit(c, wid, data={"name": "x" * 501, "email": "a@b.co"}).status_code == 422


def test_honeypot_silently_dropped(setup):
    c, h, wid = setup
    r = submit(c, wid, hp_website="http://spam.example")
    assert r.status_code == 201 and r.json()["status"] == "received"  # bot learns nothing
    assert c.get("/api/v1/dashboard/submissions", headers=h).json()["total"] == 0


def test_idempotency_key_stores_once(setup):
    c, h, wid = setup
    k = {"Idempotency-Key": "retry-key-12345"}
    r1, r2 = submit(c, wid, headers=k), submit(c, wid, headers=k)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"] and r2.json()["replayed"] is True
    assert c.get("/api/v1/dashboard/submissions", headers=h).json()["total"] == 1
    assert submit(c, wid, headers={"Idempotency-Key": "short"}).status_code == 400


def test_rate_limit_burst_then_recovery(make_client):
    c = make_client(ip_rate_capacity=5, ip_rate_refill_per_sec=20.0)
    h = register(c, "a@x.com")
    wid = make_widget(c, h)["id"]
    codes = [submit(c, wid, ip="5.5.5.5").status_code for _ in range(15)]
    assert codes[:5] == [201] * 5 and 429 in codes
    r = submit(c, wid, ip="5.5.5.5")
    if r.status_code == 429:
        assert int(r.headers["retry-after"]) >= 1
    assert submit(c, wid, ip="6.6.6.6").status_code == 201  # other visitors unaffected
    import time; time.sleep(0.2)
    assert submit(c, wid, ip="5.5.5.5").status_code == 201  # same visitor recovers after refill


def test_per_widget_rate_limit(make_client):
    c = make_client(widget_rate_capacity=3, widget_rate_refill_per_sec=0.01)
    h = register(c, "a@x.com")
    w1, w2 = make_widget(c, h)["id"], make_widget(c, h)["id"]
    codes = [submit(c, w1, ip=f"7.7.7.{i}").status_code for i in range(6)]  # many IPs, one widget
    assert codes[:3] == [201] * 3 and codes[3:] == [429] * 3
    assert submit(c, w2, ip="7.7.7.99").status_code == 201  # other widgets keep working
