from sqlalchemy import select

from app.db import models as m
from app.db.session import SessionLocal
from tests.conftest import upload_dataset


def test_tool_catalogue_has_schemas(client, analyst):
    tools = client.get("/api/v1/tools", headers=analyst["headers"], params={"mcp_only": True}).json()
    names = {t["name"] for t in tools}
    assert {"analyse_dataset", "search_documents", "predict_with_model", "generate_report",
            "retrieve_dataset_summary"} <= names
    assert "train_model" not in names and "clean_dataset" not in names
    for t in tools:
        assert t["input_schema"]["type"] == "object" and t["output_schema"]["type"] == "object"


def test_invoke_tool_logs_invocation(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    r = client.post("/api/v1/tools/analyse_dataset/invoke", headers=h, json={"dataset_id": ds["id"]})
    assert r.status_code == 200 and r.json()["result"]["overview"]["rows"] == 122
    r = client.post("/api/v1/tools/analyse_dataset/invoke", headers=h, json={"dataset_id": ds["id"], "evil": 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_arguments"
    r = client.post("/api/v1/tools/train_model/invoke", headers=h, json={})
    assert r.status_code == 403 and r.json()["error"]["code"] == "approval_required"
    r = client.post("/api/v1/tools/shell/invoke", headers=h, json={"cmd": "ls"})
    assert r.status_code == 422
    with SessionLocal() as db:
        rows = db.execute(select(m.ToolInvocation).where(m.ToolInvocation.actor_user_id == analyst["id"])).scalars().all()
        assert any(t.tool_name == "analyse_dataset" and t.success for t in rows)
        assert any(t.tool_name == "analyse_dataset" and not t.success for t in rows)


def test_mcp_source_cannot_reach_unexposed_tools(client, analyst):
    h = analyst["headers"]
    key = client.post("/api/v1/api-keys", headers=h, json={"name": "mcp", "scopes": ["rag:query"]}).json()["key"]
    r = client.post("/api/v1/tools/answer_from_documents/invoke", headers={"X-API-Key": key, "X-Nexus-Source": "mcp"},
                    json={"question": "hello there"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_exposed"
    with SessionLocal() as db:
        t = db.execute(select(m.ToolInvocation).where(m.ToolInvocation.source == "mcp")).scalars().all()
        assert all(x.tool_name != "answer_from_documents" for x in t)


def test_audit_has_request_id_and_no_secrets(client, analyst):
    rid = "6f1d1c9a-1111-4222-8333-944455556666"
    h = {**analyst["headers"], "X-Request-ID": rid}
    r = client.post("/api/v1/api-keys", headers=h, json={"name": "k", "scopes": ["datasets:read"]})
    full = r.json()["key"]
    with SessionLocal() as db:
        rows = db.execute(select(m.AuditLog).where(m.AuditLog.request_id == rid)).scalars().all()
        assert {"api_key.created", "http.request"} <= {x.event_type for x in rows}
        everything = str([(x.details, x.path) for x in db.execute(select(m.AuditLog)).scalars()])
        assert full not in everything and analyst["token"] not in everything


def test_denied_requests_audited(client, analyst):
    client.get("/api/v1/admin/users", headers=analyst["headers"])
    with SessionLocal() as db:
        rows = db.execute(select(m.AuditLog).where(m.AuditLog.event_type == "http.denied",
                                                   m.AuditLog.actor_user_id == analyst["id"])).scalars().all()
        assert rows and rows[-1].status_code == 403


def test_retention_purge(client, make_user):
    from datetime import UTC, datetime, timedelta

    admin = make_user("admin")
    with SessionLocal() as db:
        db.add(m.AuditLog(event_type="old", actor_type="system", created_at=datetime.now(UTC) - timedelta(days=200),
                          client_ip="1.2.3.4", details={}))
        db.add(m.AuditLog(event_type="mid", actor_type="system", created_at=datetime.now(UTC) - timedelta(days=45),
                          client_ip="1.2.3.4", details={}))
        db.commit()
    out = client.post("/api/v1/admin/maintenance/purge", headers=admin["headers"]).json()
    assert out["audit_deleted"] >= 1 and out["ip_nulled"] >= 1
    with SessionLocal() as db:
        assert db.execute(select(m.AuditLog).where(m.AuditLog.event_type == "old")).first() is None
        mid = db.execute(select(m.AuditLog).where(m.AuditLog.event_type == "mid")).scalars().first()
        assert mid is not None and mid.client_ip is None


def test_overview_status_notifications(client, analyst):
    h = analyst["headers"]
    upload_dataset(client, h)
    o = client.get("/api/v1/overview", headers=h).json()
    assert o["counts"]["datasets"] == 1 and len(o["series"]["days"]) == 14 and o["activity"]
    s = client.get("/api/v1/system/status", headers=h).json()
    assert s["llm"]["provider"] == "rules" and s["vector_store"]["ok"]
    assert isinstance(client.get("/api/v1/notifications", headers=h).json(), list)
