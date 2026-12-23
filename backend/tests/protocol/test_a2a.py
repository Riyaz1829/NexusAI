"""A2A protocol tests: the bridge runs as a separate OS process; the client uses a2a-sdk over HTTP."""

import asyncio
import os
import subprocess
import sys
import time

import httpx
import pytest
from a2a.types import TaskState
from a2a_bridge.client_demo import NexusA2AClient, describe, user_message

from app.db import models as m
from app.db.session import SessionLocal
from tests.conftest import classification_csv, upload_dataset, upload_document
from tests.protocol.conftest import REPO, _free_port, make_key

pytestmark = pytest.mark.protocol
TRAIN = {"task": "classification", "target": "churned"}


@pytest.fixture(scope="module")
def bridge_url(live_url, tmp_path_factory):
    port = _free_port()
    log = open(tmp_path_factory.mktemp("a2a") / "bridge.log", "wb")  # a PIPE nobody reads would block the bridge
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen([sys.executable, "-m", "a2a_bridge.server", "--port", str(port), "--backend", live_url],
                            cwd=str(REPO), env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            try:
                if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise AssertionError("A2A bridge did not start")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def run(coro):
    return asyncio.run(coro)


def test_agent_card_is_public_and_describes_security(bridge_url):
    card = httpx.get(f"{bridge_url}/.well-known/agent-card.json").json()
    assert card["name"] == "NexusAI Supervisor"
    assert {s["id"] for s in card["skills"]} == {"business-analysis", "document-research", "ml-prediction", "report"}
    bindings = {i["protocolBinding"] for i in card["supportedInterfaces"]}
    assert bindings == {"JSONRPC", "HTTP+JSON"}
    assert card["securitySchemes"]["nexusApiKey"]["apiKeySecurityScheme"]["name"] == "X-API-Key"


def test_rpc_requires_valid_key_with_agents_run(client, analyst, bridge_url):
    body = {"jsonrpc": "2.0", "id": 1, "method": "GetTask", "params": {"id": "x"}}
    assert httpx.post(f"{bridge_url}/a2a/jsonrpc", json=body).status_code == 401
    assert httpx.post(f"{bridge_url}/a2a/jsonrpc", json=body, headers={"X-API-Key": "nxs_bogus_bogus"}).status_code == 401
    read_only = make_key(client, analyst["headers"], ["agents:read"])
    assert httpx.post(f"{bridge_url}/a2a/jsonrpc", json=body, headers={"X-API-Key": read_only}).status_code == 403


def test_document_research_task_completes_with_verified_citations(client, analyst, bridge_url):
    doc = upload_document(client, analyst["headers"])
    assert doc["status"] == "indexed"
    key = make_key(client, analyst["headers"], ["agents:run", "agents:read", "documents:read", "rag:query"])

    async def go():
        async with NexusA2AClient(bridge_url, key) as c:
            t = await c.send(user_message("What is the hotel nightly limit in the travel policy?"))
            if t.status.state != TaskState.TASK_STATE_COMPLETED:
                t = await c.wait(t.id)
            return t
    task = run(go())
    d = describe(task)
    assert d["state"] == "TASK_STATE_COMPLETED", d
    names = [a["name"] for a in d["artifacts"]]
    assert names == ["answer", "result"]
    result = d["artifacts"][1]["data"][0]
    docs = [c for c in result["citations"] if c["type"] == "document"]
    assert docs, result
    assert all(c["id"] == doc["id"] for c in docs)  # proto Value carries numbers as doubles; 1.0 == 1
    with SessionLocal() as db:
        row = db.get(m.A2ATask, task.id)
        assert row is not None and row.state == "completed" and row.owner_id == analyst["id"]
        arun = db.get(m.AgentRun, row.run_id)
        assert arun is not None and arun.source == "a2a" and arun.api_key_id is not None


def test_approval_maps_to_input_required_then_resumes(client, analyst, bridge_url):
    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(), "churn.csv")
    key = make_key(client, h, ["agents:run", "agents:read", "ml:train", "ml:read", "datasets:read"])

    async def start():
        async with NexusA2AClient(bridge_url, key) as c:
            t = await c.send(user_message(f"train a model on dataset {ds['id']}", TRAIN))
            return t if t.status.state != TaskState.TASK_STATE_WORKING else await c.wait(t.id)
    task = run(start())
    d = describe(task)
    assert d["state"] == "TASK_STATE_INPUT_REQUIRED", d
    assert "approval" in d["status_message"]
    # approvals cannot be granted with an API key (so not over A2A); a human approves in NexusAI
    ap = [a for a in client.get("/api/v1/approvals", headers=h).json()][0]
    assert client.post(f"/api/v1/approvals/{ap['id']}/approve", headers={"X-API-Key": key}).status_code == 403
    assert client.post(f"/api/v1/approvals/{ap['id']}/approve", headers=h).status_code == 200

    async def resume():
        async with NexusA2AClient(bridge_url, key) as c:
            t = await c.send(user_message("approved, continue", task_id=task.id, context_id=task.context_id))
            return t if t.status.state == TaskState.TASK_STATE_COMPLETED else await c.wait(t.id, timeout=180)
    done = run(resume())
    assert describe(done)["state"] == "TASK_STATE_COMPLETED", describe(done)
    with SessionLocal() as db:
        assert db.query(m.MLModel).filter(m.MLModel.owner_id == analyst["id"]).count() >= 1


def test_cancel_interrupted_task_cancels_backend_run(client, analyst, bridge_url):
    h = analyst["headers"]
    ds = upload_dataset(client, h, classification_csv(), "churn.csv")
    key = make_key(client, h, ["agents:run", "agents:read", "ml:train", "datasets:read"])

    async def go():
        async with NexusA2AClient(bridge_url, key) as c:
            t = await c.send(user_message(f"train a model on dataset {ds['id']}", TRAIN))
            if t.status.state != TaskState.TASK_STATE_INPUT_REQUIRED:
                t = await c.wait(t.id)
            assert t.status.state == TaskState.TASK_STATE_INPUT_REQUIRED
            return await c.cancel(t.id)
    task = run(go())
    assert describe(task)["state"] == "TASK_STATE_CANCELED"
    with SessionLocal() as db:
        row = db.get(m.A2ATask, task.id)
        assert row is not None and row.state == "canceled"
        assert db.get(m.AgentRun, row.run_id).status == "cancelled"


def test_tasks_are_isolated_between_workspaces(client, analyst, make_user, bridge_url):
    upload_document(client, analyst["headers"])
    mine = make_key(client, analyst["headers"], ["agents:run", "agents:read", "documents:read", "rag:query"])
    other = make_user()
    theirs = make_key(client, other["headers"], ["agents:run", "agents:read"])

    async def go():
        async with NexusA2AClient(bridge_url, mine) as c:
            t = await c.send(user_message("What is the hotel nightly limit?"), wait=False)
        async with NexusA2AClient(bridge_url, theirs) as c2:
            try:
                await c2.get(t.id)
            except Exception as exc:  # TaskNotFoundError surfaces as an A2A client error
                return str(exc)
            return None
    err = run(go())
    assert err is not None and "not found" in err.lower()


def test_backend_refusal_becomes_rejected_task(client, analyst, bridge_url):
    key = make_key(client, analyst["headers"], ["agents:run", "agents:read"])

    async def go():
        async with NexusA2AClient(bridge_url, key) as c:
            return await c.send(user_message("hi"))
    task = run(go())
    assert describe(task)["state"] == "TASK_STATE_REJECTED"
