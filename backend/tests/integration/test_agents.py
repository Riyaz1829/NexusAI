from sqlalchemy import select

from app.db import models as m
from app.db.session import SessionLocal
from app.llm import gateway
from tests.conftest import classification_csv, upload_dataset, upload_document, wait_for

DONE = ("completed", "completed_with_errors", "failed", "cancelled", "awaiting_approval")


def _wait(client, h, rid):
    return wait_for(lambda: (r := client.get(f"/api/v1/agents/runs/{rid}", headers=h).json())["status"] in DONE and r, 120)


def test_roster(client, analyst):
    r = client.get("/api/v1/agents", headers=analyst["headers"]).json()
    assert [a["name"] for a in r] == ["supervisor", "data_analyst", "document_research", "ml_prediction", "report"]


def test_multi_agent_run_with_report(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    upload_document(client, h)
    req = f"Analyse dataset {ds['id']} for missing values, check what the policy says about the hotel limit in London, and write a report"
    run = client.post("/api/v1/agents/runs", headers=h, json={"request": req}).json()
    assert run["planner"] == "rules"
    agents = [s["agent"] for s in run["plan"]["steps"]]
    assert agents == ["data_analyst", "document_research", "report"]
    run = _wait(client, h, run["id"])
    assert run["status"] == "completed", run
    assert [s["status"] for s in run["steps"]] == ["completed"] * 3
    tools = [t["tool"] for t in run["tool_calls"]]
    assert "analyse_dataset" in tools and "answer_from_documents" in tools and "generate_report" in tools
    report = run["final_output"]["report"]
    assert report and client.get(f"/api/v1/reports/{report['report_id']}/download?format=pdf", headers=h).status_code == 200
    doc_result = next(r for r in run["final_output"]["results"] if r["agent"] == "document_research")
    assert doc_result["facts"]["citations"]


def test_training_requires_approval_then_runs(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(150), "c.csv")
    run = client.post("/api/v1/agents/runs", headers=h, json={
        "request": f"train a model on dataset {ds['id']}",
        "context": {"task": "classification", "target": "churned"}}).json()
    run = _wait(client, h, run["id"])
    assert run["status"] == "awaiting_approval"
    ap = client.get("/api/v1/approvals", headers=h).json()
    mine = [a for a in ap if a["run_id"] == run["id"]]
    assert mine and mine[0]["action"] == "train_model"
    with SessionLocal() as db:  # nothing was trained before approval
        assert db.execute(select(m.MLModel).where(m.MLModel.owner_id == analyst["id"])).first() is None
    key = client.post("/api/v1/api-keys", headers=h, json={"name": "k", "scopes": ["agents:run", "agents:read"]}).json()
    assert client.post(f"/api/v1/approvals/{mine[0]['id']}/approve", headers={"X-API-Key": key["key"]}).status_code == 403
    assert client.post(f"/api/v1/approvals/{mine[0]['id']}/approve", headers=h).status_code == 200
    assert client.post(f"/api/v1/approvals/{mine[0]['id']}/approve", headers=h).status_code == 409
    run = wait_for(lambda: (r := client.get(f"/api/v1/agents/runs/{run['id']}", headers=h).json())["status"]
                   in ("completed", "completed_with_errors") and r, 60)
    assert run["status"] == "completed"
    with SessionLocal() as db:
        assert db.execute(select(m.MLModel).where(m.MLModel.owner_id == analyst["id"])).first() is not None


def test_rejection_skips_step(client, analyst, make_user):
    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(150), "c.csv")
    run = client.post("/api/v1/agents/runs", headers=h, json={
        "request": f"train a model on dataset {ds['id']} and analyse dataset {ds['id']}",
        "context": {"task": "classification", "target": "churned"}}).json()
    run = _wait(client, h, run["id"])
    ap = [a for a in client.get("/api/v1/approvals", headers=h).json() if a["run_id"] == run["id"]][0]
    other = make_user()
    assert client.post(f"/api/v1/approvals/{ap['id']}/approve", headers=other["headers"]).status_code == 404
    admin = make_user("admin")
    assert client.post(f"/api/v1/approvals/{ap['id']}/approve", headers=admin["headers"]).status_code == 404
    assert client.post(f"/api/v1/approvals/{ap['id']}/reject", headers=h).status_code == 200
    run = wait_for(lambda: (r := client.get(f"/api/v1/agents/runs/{run['id']}", headers=h).json())["status"]
                   in ("completed", "completed_with_errors", "failed") and r, 60)
    assert run["plan"]["step_state"][-1] == "rejected"


def test_step_failure_is_recorded(client, analyst):
    h = analyst["headers"]
    run = client.post("/api/v1/agents/runs", headers=h, json={"request": "analyse dataset 987654"}).json()
    run = _wait(client, h, run["id"])
    assert run["status"] == "failed" and run["steps"][0]["status"] == "failed"
    assert "not found" in run["steps"][0]["error"].lower()


def test_cancel_awaiting_run(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(150), "c.csv")
    run = client.post("/api/v1/agents/runs", headers=h, json={"request": f"train a model on dataset {ds['id']}",
                                                               "context": {"task": "classification", "target": "churned"}}).json()
    _wait(client, h, run["id"])
    r = client.post(f"/api/v1/agents/runs/{run['id']}/cancel", headers=h).json()
    assert r["status"] == "cancelled"
    assert client.post(f"/api/v1/agents/runs/{run['id']}/cancel", headers=h).status_code == 409


def test_llm_planner_uses_function_calls_and_validates(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)

    class Planner(gateway.LLM):
        def tool_calls(self, system, user, tools):
            assert {t.name for t in tools} == {"data_analyst", "document_research", "ml_prediction", "report"}
            return [{"name": "report", "args": {"title": "x"}}, {"name": "data_analyst", "args": {"dataset_id": ds["id"]}},
                    {"name": "rm_rf", "args": {}}]

        def text(self, system, user):
            return "The dataset has 999999 rows."  # invented number must be rejected

    gateway.set_override(Planner("fake", "planner"))
    run = client.post("/api/v1/agents/runs", headers=h, json={"request": "look at my data and report"}).json()
    assert run["planner"] == "fake:planner"
    assert [s["agent"] for s in run["plan"]["steps"]] == ["data_analyst", "report"]
    run = _wait(client, h, run["id"])
    assert run["status"] == "completed"
    da = run["final_output"]["results"][0]
    assert da["narrated_by"] == "rules" and any("unverified" in w for w in da["warnings"])


def test_planner_falls_back_when_llm_down(client, analyst):
    h = analyst["headers"]
    upload_dataset(client, h)

    class Down(gateway.LLM):
        def tool_calls(self, system, user, tools):
            raise gateway.LLMUnavailable("connection refused")

        def text(self, system, user):
            raise gateway.LLMUnavailable("connection refused")

    gateway.set_override(Down("ollama", "llama3.2"))
    run = client.post("/api/v1/agents/runs", headers=h, json={"request": "analyse my dataset"}).json()
    assert run["planner"] == "rules" and any("keyword planner used" in n for n in run["plan"]["notes"])


def test_guessed_focus_columns_are_ignored_with_warning(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    from app.agents import specialists as sp
    from app.agents.tools import ToolContext
    from app.core.principal import Principal
    from app.db.session import SessionLocal as SL

    with SL() as db:
        u = db.get(m.User, analyst["id"])
        p = Principal(u.id, u.role, u.id, u.email, frozenset({"datasets:read"}), None, "ui")
        res = sp.data_analyst(ToolContext(db, p, "agent"),
                              sp.DataParams(dataset_id=ds["id"], focus_columns=["refund_window"]))
    assert res.facts["overview"]["rows"] == 122
    assert any("refund_window" in w for w in res.warnings)


def test_failed_step_is_named_in_final_answer(client, analyst):
    h = analyst["headers"]
    run = client.post("/api/v1/agents/runs", headers=h, json={"request": "analyse dataset 987654"}).json()
    run = _wait(client, h, run["id"])
    assert "failed" in run["final_output"]["answer"]


def test_report_only_llm_plan_is_rejected_for_keyword_plan(client, analyst):
    """llama3.2 once planned only a report for 'Analyse dataset N ... and produce a report'."""
    h = analyst["headers"]
    ds = upload_dataset(client, h)

    class ReportOnly(gateway.LLM):
        def tool_calls(self, system, user, tools):
            return [{"name": "report", "args": {"title": "Analysis Report"}}]

        def text(self, system, user):
            raise gateway.LLMUnavailable("narration off")

    gateway.set_override(ReportOnly("fake", "reportonly"))
    run = client.post("/api/v1/agents/runs", headers=h,
                      json={"request": f"Analyse dataset {ds['id']} and produce a report"}).json()
    assert run["planner"] == "rules"
    assert [s["agent"] for s in run["plan"]["steps"]] == ["data_analyst", "report"]
    assert any("only a report" in n for n in run["plan"]["notes"])
    assert _wait(client, h, run["id"])["status"] == "completed"


def test_llm_plan_gets_named_steps_it_omitted(client, analyst):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    upload_document(client, h)

    class Partial(gateway.LLM):
        def tool_calls(self, system, user, tools):
            return [{"name": "data_analyst", "args": {"dataset_id": ds["id"]}}]

    gateway.set_override(Partial("fake", "partial"))
    run = client.post("/api/v1/agents/runs", headers=h, json={
        "request": f"Analyse dataset {ds['id']}, check the travel policy for the hotel limit, and produce a report"}).json()
    assert run["planner"] == "fake:partial"
    assert [s["agent"] for s in run["plan"]["steps"]] == ["data_analyst", "document_research", "report"]
    assert any("omitted" in n and "document_research" in n for n in run["plan"]["notes"])


def test_restart_closes_out_interrupted_runs_and_training(client, analyst):
    """Jobs run on threads in the API process; after a restart nothing is still working on them."""
    from app.services import maintenance

    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(), "churn.csv")
    done = _wait(client, h, client.post("/api/v1/agents/runs", headers=h,
                                        json={"request": f"analyse dataset {ds['id']}"}).json()["id"])
    waiting = _wait(client, h, client.post("/api/v1/agents/runs", headers=h, json={
        "request": f"train a classification model on dataset {ds['id']}",
        "context": {"dataset_id": ds["id"], "task": "classification", "target": "churned"}}).json()["id"])
    assert waiting["status"] == "awaiting_approval"
    trained = client.post("/api/v1/ml/train", headers=h, json={"dataset_id": ds["id"], "task": "classification",
                                                               "target": "churned", "algorithms": ["logistic_regression"]})
    mid = trained.json()[0]["id"]
    wait_for(lambda: client.get(f"/api/v1/ml/models/{mid}", headers=h).json()["status"] in ("ready", "failed"), 120)
    with SessionLocal() as db:  # simulate a crash mid-run and mid-training
        db.get(m.AgentRun, done["id"]).status = "running"
        db.get(m.MLModel, mid).status = "training"
        db.commit()

    counts = maintenance.recover_interrupted_jobs()
    assert counts["runs"] >= 1
    run = client.get(f"/api/v1/agents/runs/{done['id']}", headers=h).json()
    assert run["status"] == "failed" and "interrupted" in (run.get("error") or "")
    assert client.get(f"/api/v1/agents/runs/{waiting['id']}", headers=h).json()["status"] == "awaiting_approval"
    assert counts["models"] >= 1
    assert client.get(f"/api/v1/ml/models/{mid}", headers=h).json()["status"] == "failed"
