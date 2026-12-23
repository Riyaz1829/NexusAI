"""MCP integration: discovery, scoped auth, structured results, errors, logging, and a real stdio transport."""

import asyncio
import os
import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp_server.server import Backend, build_server
from sqlalchemy import select

from app.db import models as m
from app.db.session import SessionLocal
from tests.conftest import upload_dataset, upload_document
from tests.protocol.conftest import REPO, make_key

pytestmark = pytest.mark.protocol
MCP_TOOLS = {"list_datasets", "retrieve_dataset_summary", "analyse_dataset", "search_documents", "list_models",
             "predict_with_model", "generate_report"}


def test_mcp_discovery_and_calls_in_process(client, analyst, live_url):
    h = analyst["headers"]
    ds = upload_dataset(client, h)
    upload_document(client, h)
    key = make_key(client, h, ["datasets:read", "rag:query", "ml:read", "ml:predict", "reports:write"])

    async def go():
        async with Client(build_server(Backend(live_url, key))) as c:
            tools = await c.list_tools()
            names = {t.name for t in tools.tools}
            assert names == MCP_TOOLS
            t = next(t for t in tools.tools if t.name == "analyse_dataset")
            assert t.input_schema["required"] == ["dataset_id"] and t.output_schema["type"] == "object"
            r = await c.call_tool("analyse_dataset", {"dataset_id": ds["id"]})
            assert not r.is_error and r.structured_content["overview"]["rows"] == 122
            s = await c.call_tool("search_documents", {"query": "hotel accommodation in London"})
            assert not s.is_error and s.structured_content["evidence"][0]["filename"] == "policy.txt"
            rep = await c.call_tool("generate_report", {"kind": "dataset", "dataset_id": ds["id"]})
            assert not rep.is_error and rep.structured_content["report_id"]
            bad = await c.call_tool("analyse_dataset", {"dataset_id": "x"})
            assert bad.is_error and "invalid arguments" in bad.content[0].text
            missing = await c.call_tool("analyse_dataset", {"dataset_id": 999999})
            assert missing.is_error and "not_found" in missing.content[0].text
            nope = await c.call_tool("train_model", {})
            assert nope.is_error

    asyncio.run(go())
    with SessionLocal() as db:
        rows = db.execute(select(m.ToolInvocation).where(m.ToolInvocation.source == "mcp",
                                                         m.ToolInvocation.actor_user_id == analyst["id"])).scalars().all()
        assert {r.tool_name for r in rows} >= {"analyse_dataset", "search_documents", "generate_report"}
        assert all(r.api_key_id for r in rows)


def test_mcp_lists_only_permitted_tools(client, analyst, live_url):
    key = make_key(client, analyst["headers"], ["datasets:read"])

    async def go():
        async with Client(build_server(Backend(live_url, key))) as c:
            names = {t.name for t in (await c.list_tools()).tools}
            assert names == {"list_datasets", "retrieve_dataset_summary", "analyse_dataset"}
            r = await c.call_tool("search_documents", {"query": "anything at all"})
            assert r.is_error

    asyncio.run(go())


def test_mcp_revoked_key_fails(client, analyst, live_url):
    r = client.post("/api/v1/api-keys", headers=analyst["headers"], json={"name": "x", "scopes": ["datasets:read"]}).json()
    client.post(f"/api/v1/api-keys/{r['api_key']['id']}/revoke", headers=analyst["headers"])

    async def go():
        async with Client(build_server(Backend(live_url, r["key"]))) as c:
            await c.list_tools()

    with pytest.raises(Exception):
        asyncio.run(go())


def test_mcp_over_real_stdio_subprocess(client, analyst, live_url):
    upload_dataset(client, analyst["headers"])
    key = make_key(client, analyst["headers"], ["datasets:read"])
    env = {**os.environ, "NEXUS_API_URL": live_url, "NEXUS_API_KEY": key, "PYTHONPATH": str(REPO)}
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], env=env, cwd=str(REPO))

    async def go():
        async with Client(params) as c:
            names = {t.name for t in (await c.list_tools()).tools}
            assert "analyse_dataset" in names
            r = await c.call_tool("list_datasets", {})
            assert not r.is_error and r.structured_content["datasets"]

    asyncio.run(go())
