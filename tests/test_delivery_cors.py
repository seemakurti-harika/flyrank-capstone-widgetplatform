from tests.conftest import make_widget, register, submit


def test_config_cache_headers_and_etag(client):
    w = make_widget(client, register(client, "a@x.com"), notify_email="o@x.com", webhook_url="https://example.com/hook")
    r = client.get(f"/widgets/{w['id']}/config")
    assert r.status_code == 200
    assert "max-age=60" in r.headers["cache-control"]
    assert r.headers["access-control-allow-origin"] == "*"
    body = r.json()
    assert "notify_email" not in body and "webhook_url" not in body and "tenant_id" not in body  # owner-private data stays private
    assert len(r.content) < 2000
    r2 = client.get(f"/widgets/{w['id']}/config", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304
    assert client.get("/widgets/doesnotexist/config").status_code == 404


def test_loader_and_versioned_bundle(client):
    loader = client.get("/widget.js?id=abc")
    assert loader.status_code == 200 and "javascript" in loader.headers["content-type"]
    assert "max-age=300" in loader.headers["cache-control"]
    assert "/static/widget.v1.js" in loader.text
    b = client.get("/static/widget.v1.js")
    assert b.status_code == 200
    assert b.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert client.get("/static/widget.v1.js", headers={"If-None-Match": b.headers["etag"]}).status_code == 304
    assert client.get("/static/../../etc/passwd").status_code == 404
    assert client.get("/static/widget.v99.js").status_code == 404


def test_preflight(client):
    r = client.options("/submissions", headers={"Origin": "http://localhost:5500", "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "content-type,idempotency-key"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "*"
    assert "POST" in r.headers["access-control-allow-methods"]
    assert "idempotency-key" in r.headers["access-control-allow-headers"].lower()


def test_cors_on_actual_and_error_responses_but_not_admin(client):
    w = make_widget(client, register(client, "a@x.com"))
    assert submit(client, w["id"]).headers["access-control-allow-origin"] == "*"
    assert submit(client, w["id"], data={"name": ""}).headers["access-control-allow-origin"] == "*"  # 422 still readable by the page
    assert "access-control-allow-origin" not in client.get("/api/v1/widgets").headers  # admin API is not browser-callable cross-origin


def test_allowed_origins(client):
    w = make_widget(client, register(client, "a@x.com"), allowed_origins=["https://shop.example"])
    assert submit(client, w["id"], headers={"Origin": "https://evil.example"}).status_code == 403
    assert submit(client, w["id"], headers={"Origin": "https://shop.example"}).status_code == 201
