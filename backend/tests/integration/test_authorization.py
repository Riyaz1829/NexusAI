"""Cross-user isolation (docs §7.2): user B gets 404 for every resource type of user A."""

import io

from tests.conftest import classification_csv, upload_dataset, upload_document, wait_for


def _model(client, h, ds_id):
    r = client.post("/api/v1/ml/train", headers=h, json={"dataset_id": ds_id, "task": "classification", "target": "churned",
                                                          "algorithms": ["logistic_regression"]})
    assert r.status_code == 202, r.text
    mid = r.json()[0]["id"]
    wait_for(lambda: client.get(f"/api/v1/ml/models/{mid}", headers=h).json()["status"] == "ready")
    return mid


def test_cross_user_isolation_all_resources(client, make_user):
    a, b = make_user(), make_user()
    ha, hb = a["headers"], b["headers"]
    ds = upload_dataset(client, ha, classification_csv(120), "c.csv")
    doc = upload_document(client, ha)
    mid = _model(client, ha, ds["id"])
    rep = client.post("/api/v1/reports", headers=ha, json={"kind": "dataset", "dataset_id": ds["id"]}).json()["report_id"]
    chat = client.post("/api/v1/rag/ask", headers=ha, json={"question": "hotel limit per night in London"}).json()
    run = client.post("/api/v1/agents/runs", headers=ha, json={"request": f"analyse dataset {ds['id']}"}).json()

    reads = [f"/api/v1/datasets/{ds['id']}", f"/api/v1/datasets/{ds['id']}/preview", f"/api/v1/datasets/{ds['id']}/profile",
             f"/api/v1/datasets/{ds['id']}/versions", f"/api/v1/datasets/{ds['id']}/download",
             f"/api/v1/documents/{doc['id']}", f"/api/v1/documents/{doc['id']}/pages", f"/api/v1/documents/{doc['id']}/file",
             f"/api/v1/ml/models/{mid}", f"/api/v1/ml/models/{mid}/evaluation", f"/api/v1/reports/{rep}",
             f"/api/v1/reports/{rep}/download", f"/api/v1/chat/sessions/{chat['session_id']}/messages",
             f"/api/v1/agents/runs/{run['id']}"]
    for url in reads:
        r = client.get(url, headers=hb)
        assert r.status_code == 404, (url, r.status_code)
    writes = [("post", f"/api/v1/datasets/{ds['id']}/clean", {"operation": "drop_duplicates"}),
              ("post", f"/api/v1/datasets/{ds['id']}/summary", None),
              ("post", f"/api/v1/ml/models/{mid}/predict", {"rows": [{"age": 30}]}),
              ("post", f"/api/v1/documents/{doc['id']}/reindex", None),
              ("post", "/api/v1/rag/ask", {"question": "anything here", "session_id": chat["session_id"]}),
              ("post", f"/api/v1/agents/runs/{run['id']}/cancel", None),
              ("post", "/api/v1/ml/train", {"dataset_id": ds["id"], "task": "classification", "target": "churned",
                                            "algorithms": ["logistic_regression"]}),
              ("post", "/api/v1/reports", {"kind": "model", "model_id": mid})]
    for method, url, body in writes:
        r = getattr(client, method)(url, headers=hb, json=body)
        assert r.status_code == 404, (url, r.status_code, r.text)
    for url in [f"/api/v1/datasets/{ds['id']}", f"/api/v1/documents/{doc['id']}", f"/api/v1/ml/models/{mid}",
                f"/api/v1/reports/{rep}", f"/api/v1/chat/sessions/{chat['session_id']}"]:
        assert client.delete(url, headers=hb).status_code == 404, url
    # B's lists are empty; RAG for B never returns A's chunks
    assert client.get("/api/v1/datasets", headers=hb).json() == []
    s = client.post("/api/v1/rag/search", headers=hb, json={"query": "hotel accommodation London"}).json()
    assert s["evidence"] == []
    # A still has everything
    assert client.get(f"/api/v1/datasets/{ds['id']}", headers=ha).status_code == 200


def test_viewer_read_only_attached_workspace(client, make_user):
    a = make_user()
    ds = upload_dataset(client, a["headers"])
    v = make_user("viewer", viewer_of=a["id"])
    hv = v["headers"]
    assert client.get(f"/api/v1/datasets/{ds['id']}", headers=hv).status_code == 200
    r = client.post("/api/v1/datasets", headers=hv, files={"file": ("x.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")})
    assert r.status_code == 403
    assert client.post("/api/v1/agents/runs", headers=hv, json={"request": "analyse data"}).status_code == 403
    assert client.post("/api/v1/rag/ask", headers=hv, json={"question": "anything at all"}).status_code == 403
    assert client.delete(f"/api/v1/datasets/{ds['id']}", headers=hv).status_code == 403


def test_admin_exceptions(client, make_user):
    a = make_user()
    admin = make_user("admin")
    ds = upload_dataset(client, a["headers"])
    doc = upload_document(client, a["headers"])
    ha = admin["headers"]
    # metadata yes, content no
    res = client.get("/api/v1/admin/resources", headers=ha).json()
    assert any(d["id"] == ds["id"] for d in res["datasets"])
    assert client.get(f"/api/v1/datasets/{ds['id']}/preview", headers=ha).status_code == 404
    assert client.get(f"/api/v1/documents/{doc['id']}/pages", headers=ha).status_code == 404
    # analysts cannot use admin endpoints
    assert client.get("/api/v1/admin/users", headers=a["headers"]).status_code == 403
    # admin may delete across users, and it is audited with the target owner
    assert client.delete(f"/api/v1/datasets/{ds['id']}", headers=ha).status_code == 204
    logs = client.get("/api/v1/admin/audit-logs", headers=ha, params={"event_type": "dataset.deleted"}).json()
    assert any(log["target_owner_id"] == a["id"] and log["details"].get("cross_user_admin") for log in logs)
    assert client.get(f"/api/v1/datasets/{ds['id']}", headers=a["headers"]).status_code == 404


def test_admin_cannot_mint_keys_for_others_and_last_admin_protected(client, make_user):
    a = make_user()
    admin = make_user("admin")
    k = client.post("/api/v1/api-keys", headers=a["headers"], json={"name": "k", "scopes": ["datasets:read"]}).json()
    kid = k["api_key"]["id"]
    assert client.post(f"/api/v1/api-keys/{kid}/rotate", headers=admin["headers"]).status_code == 404
    assert client.post(f"/api/v1/admin/api-keys/{kid}/revoke", headers=admin["headers"]).status_code == 200
    from sqlalchemy import update

    from app.db import models as m
    from app.db.session import SessionLocal

    with SessionLocal() as db:  # make this the only admin
        db.execute(update(m.User).where(m.User.role == "admin", m.User.id != admin["id"]).values(role="analyst"))
        db.commit()
    r = client.patch(f"/api/v1/admin/users/{admin['id']}", headers=admin["headers"], json={"role": "analyst"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_admin"
