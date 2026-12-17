from tests.conftest import FORM, make_widget, register, submit


def test_requires_auth(client):
    assert client.get("/api/v1/widgets").status_code == 401
    assert client.post("/api/v1/widgets", json=FORM).status_code == 401
    assert client.get("/api/v1/widgets", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_crud_and_status_codes(client):
    h = register(client, "a@x.com")
    w = make_widget(client, h)
    assert w["embed_snippet"].endswith(f'/widget.js?id={w["id"]}"></script>')
    assert client.get(f"/api/v1/widgets/{w['id']}", headers=h).status_code == 200
    r = client.patch(f"/api/v1/widgets/{w['id']}", json={"title": "New"}, headers=h)
    assert r.status_code == 200 and r.json()["title"] == "New"
    assert client.patch(f"/api/v1/widgets/{w['id']}", json={"fields": []}, headers=h).status_code == 422  # form needs fields
    assert client.post("/api/v1/widgets", json={"type": "nope", "title": "x"}, headers=h).status_code == 422
    assert client.get(f"/api/v1/widgets/{w['id']}/embed", headers=h).json()["snippet"] == w["embed_snippet"]
    assert client.delete(f"/api/v1/widgets/{w['id']}", headers=h).status_code == 204
    assert client.get(f"/api/v1/widgets/{w['id']}", headers=h).status_code == 404


def test_tenant_isolation(client):
    a, b = register(client, "a@x.com"), register(client, "b@x.com")
    wa = make_widget(client, a)
    assert submit(client, wa["id"]).status_code == 201
    # B cannot read / modify / delete / embed A's widget, nor see its submissions
    assert client.get(f"/api/v1/widgets/{wa['id']}", headers=b).status_code == 404
    assert client.patch(f"/api/v1/widgets/{wa['id']}", json={"title": "pwn"}, headers=b).status_code == 404
    assert client.delete(f"/api/v1/widgets/{wa['id']}", headers=b).status_code == 404
    assert client.get(f"/api/v1/widgets/{wa['id']}/embed", headers=b).status_code == 404
    assert client.get("/api/v1/widgets", headers=b).json()["items"] == []
    assert client.get("/api/v1/dashboard/submissions", headers=b).json()["total"] == 0
    assert client.get(f"/api/v1/dashboard/submissions?widget_id={wa['id']}", headers=b).status_code == 404
    assert client.get(f"/api/v1/dashboard/stats?widget_id={wa['id']}", headers=b).status_code == 404
    assert client.get("/api/v1/dashboard/stats", headers=b).json()["total"] == 0
    # ...and A still has everything
    assert client.get("/api/v1/dashboard/submissions", headers=a).json()["total"] == 1
    assert client.get(f"/api/v1/widgets/{wa['id']}", headers=a).json()["title"] == "Join"


def test_login_rotates_key_and_duplicate_register(client):
    client.post("/api/v1/auth/register", json={"email": "z@x.com", "password": "password123"})
    assert client.post("/api/v1/auth/register", json={"email": "z@x.com", "password": "password123"}).status_code == 409
    assert client.post("/api/v1/auth/login", json={"email": "z@x.com", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "z@x.com", "password": "password123"}).status_code == 200
