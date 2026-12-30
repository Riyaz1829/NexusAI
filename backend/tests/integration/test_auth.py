from app.core import ratelimit
from tests.conftest import PASSWORD


def test_register_login_me(client, make_user):
    u = make_user()
    r = client.get("/api/v1/auth/me", headers=u["headers"])
    assert r.status_code == 200 and r.json()["email"] == u["email"] and r.json()["role"] == "analyst"
    assert "hashed_password" not in r.json()


def test_invalid_credentials_and_audit(client, make_user):
    u = make_user()
    r = client.post("/api/v1/auth/login", json={"email": u["email"], "password": "wrong-password"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    r = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever-123"})
    assert r.status_code == 401
    from sqlalchemy import select

    from app.db import models as m
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        ev = db.execute(select(m.AuditLog).where(m.AuditLog.event_type == "auth.login_failed",
                                                 m.AuditLog.actor_user_id == u["id"])).scalars().all()
        assert ev and "wrong-password" not in str([e.details for e in ev])


def test_duplicate_registration_and_weak_password(client, make_user):
    u = make_user()
    r = client.post("/api/v1/auth/register", json={"email": u["email"], "password": PASSWORD})
    assert r.status_code == 409
    r = client.post("/api/v1/auth/register", json={"email": "new@example.com", "password": "short"})
    assert r.status_code == 422


def test_unauthenticated_and_bad_token(client):
    assert client.get("/api/v1/datasets").status_code == 401
    assert client.get("/api/v1/datasets", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401


def test_login_rate_limited(client, settings, monkeypatch):
    monkeypatch.setattr(settings, "rate_login", "3/minute")
    ratelimit.reset()
    codes = [client.post("/api/v1/auth/login", json={"email": "x@example.com", "password": "nope-nope"}).status_code
             for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3] == 429


def test_change_password_and_inactive_user(client, make_user):
    u = make_user()
    r = client.post("/api/v1/auth/change-password", headers=u["headers"],
                    json={"current_password": PASSWORD, "new_password": "another-long-password"})
    assert r.status_code == 200
    # Other sessions end; the returned token keeps this one going.
    assert client.get("/api/v1/auth/me", headers=u["headers"]).status_code == 401
    fresh = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=fresh).status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": u["email"], "password": PASSWORD}).status_code == 401
    assert client.post("/api/v1/auth/login",
                       json={"email": u["email"], "password": "another-long-password"}).status_code == 200


def test_request_id_propagation(client):
    rid = "2b1f7c2e-8a7e-4f39-9b5e-2a0f6b6f0d11"
    r = client.get("/api/v1/health", headers={"X-Request-ID": rid})
    assert r.headers["X-Request-ID"] == rid
    r = client.get("/api/v1/health", headers={"X-Request-ID": "not-a-uuid"})
    assert r.headers["X-Request-ID"] != "not-a-uuid"
