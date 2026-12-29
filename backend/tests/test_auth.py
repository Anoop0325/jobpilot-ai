from datetime import timedelta

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import Role, User, UserSession, utcnow


def test_every_route_requires_login():
    client = TestClient(app)
    paths = app.openapi()["paths"]
    checked = 0
    for path, methods in paths.items():
        if path not in ("/api/health", "/api/auth/login", "/api/auth/logout"):
            for method in methods:
                assert client.request(method, path.format(candidate_id=1, resume_id=1, source_id=1, job_id=1), json={}).status_code == 401
                checked += 1
    assert checked == 22


def test_viewer_is_read_only(login, admin):
    cid = admin.post("/api/candidates", json={"full_name": "A", "email": "a@example.com"}).json()["id"]
    viewer = login(Role.VIEWER)
    assert viewer.get("/api/candidates").status_code == 200
    assert viewer.get(f"/api/candidates/{cid}").status_code == 200
    body = {"full_name": "B", "email": "b@example.com"}
    for method, path, payload in [
        ("post", "", body), ("put", f"/{cid}", body), ("delete", f"/{cid}", None), ("get", f"/{cid}/export", None),
        ("put", f"/{cid}/consent", {"note": "x"}), ("delete", f"/{cid}/consent", None),
        ("post", f"/{cid}/resumes", None), ("put", f"/{cid}/resumes/1/default", None),
        ("delete", f"/{cid}/resumes/1", None),
        ("post", "/../sources", {"url": "https://jobs.lever.co/x"}), ("post", "/../sources/sync", None),
        ("post", "/bulk", {"candidate_ids": [cid], "action": "DEACTIVATE"}),
    ]:
        assert viewer.request(method, f"/api/candidates{path}", json=payload).status_code == 403, (method, path)


def test_password_and_token_are_stored_hashed(admin, db):
    assert db.scalar(select(User)).password_hash.startswith("$argon2id$")
    assert db.scalar(select(UserSession)).token_hash != admin.cookies["jobpilot_session"]


def test_logout_revokes_session(admin):
    token = admin.cookies["jobpilot_session"]
    assert admin.post("/api/auth/logout").status_code == 204
    replay = TestClient(app, cookies={"jobpilot_session": token})
    assert replay.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("change", ["expired", "disabled"])
def test_session_stops_working(admin, db, change):
    if change == "expired":
        db.scalar(select(UserSession)).expires_at = utcnow() - timedelta(seconds=1)
    else:
        db.scalar(select(User)).is_active = False
    db.commit()
    assert admin.get("/api/auth/me").status_code == 401


def test_repeated_failures_are_throttled(admin):
    client = TestClient(app)
    bad = {"email": "admin@example.com", "password": "wrong"}
    assert [client.post("/api/auth/login", json=bad).status_code for _ in range(6)] == [401] * 5 + [429]
    good = {**bad, "password": PASSWORD}
    assert client.post("/api/auth/login", json=good).status_code == 429


def test_foreign_origin_cannot_write(admin):
    body = {"full_name": "A", "email": "a@example.com"}
    assert admin.post("/api/candidates", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert admin.post("/api/candidates", json=body, headers={"Origin": "http://localhost:3000"}).status_code == 201
