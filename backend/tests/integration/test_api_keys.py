from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core import ratelimit
from app.db import models as m
from app.db.session import SessionLocal


def create_key(client, headers, scopes=("datasets:read",), **kw):
    r = client.post("/api/v1/api-keys", headers=headers, json={"name": "k", "scopes": list(scopes), **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_key_shown_once_and_hash_only(client, analyst):
    out = create_key(client, analyst["headers"])
    full = out["key"]
    assert full.startswith("nxs_")
    listed = client.get("/api/v1/api-keys", headers=analyst["headers"]).json()
    assert full not in str(listed) and listed[0]["key_prefix"] in full
    with SessionLocal() as db:
        row = db.get(m.ApiKey, out["api_key"]["id"])
        assert row.key_hash != full and full not in row.key_hash
        audit = db.execute(select(m.AuditLog)).scalars().all()
        assert all(full not in str(a.details) for a in audit)


def test_key_auth_and_scope_enforcement(client, analyst):
    full = create_key(client, analyst["headers"], scopes=("datasets:read",))["key"]
    h = {"X-API-Key": full}
    assert client.get("/api/v1/datasets", headers=h).status_code == 200
    assert client.get("/api/v1/documents", headers=h).status_code == 403
    assert client.get("/api/v1/datasets", headers={"Authorization": f"Bearer {full}"}).status_code == 200
    r = client.post("/api/v1/tools/search_documents/invoke", headers=h, json={"query": "hello world"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "insufficient_scope"
    # keys cannot create keys
    assert client.post("/api/v1/api-keys", headers=h, json={"name": "x", "scopes": ["datasets:read"]}).status_code == 403


def test_invalid_scopes_and_lifetime(client, analyst, make_user):
    r = client.post("/api/v1/api-keys", headers=analyst["headers"], json={"name": "x", "scopes": ["root"]})
    assert r.status_code == 422
    r = client.post("/api/v1/api-keys", headers=analyst["headers"],
                    json={"name": "x", "scopes": ["datasets:read"], "expires_in_days": 400})
    assert r.status_code == 422
    viewer = make_user("viewer", viewer_of=analyst["id"])
    r = client.post("/api/v1/api-keys", headers=viewer["headers"], json={"name": "x", "scopes": ["datasets:write"]})
    assert r.status_code == 403


def test_revocation_and_expiry(client, analyst):
    out = create_key(client, analyst["headers"])
    h = {"X-API-Key": out["key"]}
    assert client.post(f"/api/v1/api-keys/{out['api_key']['id']}/revoke", headers=analyst["headers"]).status_code == 200
    r = client.get("/api/v1/datasets", headers=h)
    assert r.status_code == 401 and r.json()["error"]["code"] == "api_key_revoked"
    out2 = create_key(client, analyst["headers"])
    with SessionLocal() as db:
        row = db.get(m.ApiKey, out2["api_key"]["id"])
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    r = client.get("/api/v1/datasets", headers={"X-API-Key": out2["key"]})
    assert r.status_code == 401 and r.json()["error"]["code"] == "api_key_expired"


def test_rotation_grace_period(client, analyst):
    out = create_key(client, analyst["headers"], scopes=("datasets:read", "ml:read"))
    r = client.post(f"/api/v1/api-keys/{out['api_key']['id']}/rotate", headers=analyst["headers"])
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    new = r.json()
    assert new["api_key"]["rotated_from_id"] == out["api_key"]["id"]
    assert new["api_key"]["scopes"] == ["datasets:read", "ml:read"]
    # old key still works during the grace period, but expires within it
    assert client.get("/api/v1/datasets", headers={"X-API-Key": out["key"]}).status_code == 200
    with SessionLocal() as db:
        old = db.get(m.ApiKey, out["api_key"]["id"])
        exp = old.expires_at.replace(tzinfo=old.expires_at.tzinfo or UTC)
        assert exp <= datetime.now(UTC) + timedelta(hours=24, minutes=1)
    assert client.get("/api/v1/datasets", headers={"X-API-Key": new["key"]}).status_code == 200


def test_per_key_rate_limit(client, analyst):
    out = create_key(client, analyst["headers"], rate_limit_per_minute=3)
    ratelimit.reset()
    codes = [client.get("/api/v1/datasets", headers={"X-API-Key": out["key"]}).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429


def test_forged_key_rejected(client, analyst):
    out = create_key(client, analyst["headers"])
    prefix = out["api_key"]["key_prefix"]
    forged = f"nxs_{prefix}_" + "A" * 43
    assert client.get("/api/v1/datasets", headers={"X-API-Key": forged}).status_code == 401
