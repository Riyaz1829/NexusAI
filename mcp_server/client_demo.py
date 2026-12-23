"""Demonstrates an MCP client discovering and calling NexusAI tools over stdio.

  NEXUS_API_URL=http://localhost:8000 NEXUS_API_KEY=nxs_... python -m mcp_server.client_demo
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters


def server_params() -> StdioServerParameters:
    env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}
    return StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], env=env)


async def demo() -> None:
    async with Client(server_params()) as client:
        tools = await client.list_tools()
        print(f"Discovered {len(tools.tools)} tools:")
        for t in tools.tools:
            print(f"  - {t.name}: {t.description}")
        ds = await client.call_tool("list_datasets", {})
        print("\nlist_datasets ->", json.dumps(ds.structured_content, indent=2)[:800])
        items = (ds.structured_content or {}).get("datasets", [])
        if items:
            res = await client.call_tool("analyse_dataset", {"dataset_id": items[0]["id"]})
            print("\nanalyse_dataset ->", json.dumps((res.structured_content or {}).get("insights", [])[:5], indent=2))
        res = await client.call_tool("search_documents", {"query": "How long before re-contacting a customer?"})
        print("\nsearch_documents ->", "error" if res.is_error else
              [(e["filename"], e["page_number"], round(e["similarity"], 3)) for e in res.structured_content["evidence"]])
        bad = await client.call_tool("analyse_dataset", {"dataset_id": "not-a-number"})
        print("\ninvalid arguments ->", bad.is_error, bad.content[0].text)


if __name__ == "__main__":
    asyncio.run(demo())
