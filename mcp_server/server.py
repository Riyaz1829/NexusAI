"""NexusAI MCP server.

A thin protocol adapter over the backend tool registry:

* tools/list  -> GET  /api/v1/tools?mcp_only=true   (schemas come from the backend's Pydantic models)
* tools/call  -> POST /api/v1/tools/{name}/invoke   (backend re-validates, checks scopes, logs ToolInvocation)

Authentication: the server holds one scoped NexusAI API key (env NEXUS_API_KEY). The backend
enforces that key's scopes, expiry, revocation and rate limit on every call, and records the
call with source="mcp". Only tools the key is allowed to use are listed.

Run:
  python -m mcp_server.server                         # stdio (Claude Desktop, MCP Inspector)
  python -m mcp_server.server --transport http --port 8765   # Streamable HTTP on 127.0.0.1
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import uuid
from typing import Any

import httpx
import jsonschema
import mcp_types as types
from mcp.server import Server, ServerRequestContext

log = logging.getLogger("nexus.mcp")
VERSION = "1.0.0"
INSTRUCTIONS = (
    "Tools for the NexusAI business-intelligence platform. Numbers come from computed analyses; "
    "document evidence carries backend-verified document and page references. Use list_datasets or "
    "list_models first to discover ids. Consequential actions (training, cleaning) are not exposed here."
)


class Backend:
    def __init__(self, base_url: str, api_key: str, timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        if not api_key:
            raise SystemExit("NEXUS_API_KEY is not set: create a scoped key in NexusAI (Profile > API keys)")
        self.client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                   headers={"X-API-Key": api_key, "X-Nexus-Source": "mcp",
                                            "User-Agent": f"nexusai-mcp/{VERSION}"})
        self._schemas: dict[str, dict[str, Any]] = {}

    def tools(self) -> list[dict[str, Any]]:
        r = self.client.get("/api/v1/tools", params={"mcp_only": "true"}, headers={"X-Request-ID": str(uuid.uuid4())})
        r.raise_for_status()
        tools = [t for t in r.json() if t["allowed"]]
        self._schemas = {t["name"]: t["input_schema"] for t in tools}
        return tools

    def input_schema(self, name: str) -> dict[str, Any] | None:
        if name not in self._schemas:
            self.tools()
        return self._schemas.get(name)

    def invoke(self, name: str, args: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
        rid = str(uuid.uuid4())
        r = self.client.post(f"/api/v1/tools/{name}/invoke", json=args, headers={"X-Request-ID": rid})
        try:
            body = r.json()
        except ValueError:
            body = {"error": {"code": "bad_response", "message": r.text[:200]}}
        return r.status_code, body, rid


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=message)], is_error=True)


def build_server(backend: Backend) -> Server[Any]:
    async def list_tools(ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        tools = backend.tools()
        log.info("tools/list", extra={"data": {"count": len(tools)}})
        return types.ListToolsResult(tools=[
            types.Tool(name=t["name"], title=t["name"].replace("_", " ").title(), description=t["description"],
                       input_schema=t["input_schema"], output_schema=t["output_schema"],
                       annotations=types.ToolAnnotations(read_only_hint=t["name"] != "generate_report",
                                                         destructive_hint=False, idempotent_hint=t["name"] != "generate_report",
                                                         open_world_hint=False))
            for t in tools])

    async def call_tool(ctx: ServerRequestContext[Any], params: types.CallToolRequestParams) -> types.CallToolResult:
        name, args = params.name, dict(params.arguments or {})
        start = time.perf_counter()
        schema = backend.input_schema(name)
        if schema is None:
            return _error(f"unknown or not permitted tool: {name}")
        try:
            jsonschema.validate(args, schema)
        except jsonschema.ValidationError as exc:
            return _error(f"invalid arguments for {name}: {exc.message}")
        try:
            status, body, rid = backend.invoke(name, args)
        except httpx.HTTPError as exc:
            log.warning("backend unreachable", extra={"data": {"tool": name, "error": str(exc)}})
            return _error(f"NexusAI backend unreachable: {exc.__class__.__name__}")
        ms = int((time.perf_counter() - start) * 1000)
        log.info("tools/call", extra={"data": {"tool": name, "status": status, "ms": ms, "request_id": rid}})
        if status != 200:
            err = body.get("error", {})
            return _error(f"{err.get('code', 'error')}: {err.get('message', 'request failed')} (request_id {rid})")
        result = body["result"]
        return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(result, default=str)[:20000])],
                                    structured_content=result, is_error=False)

    return Server("nexusai", version=VERSION, title="NexusAI", instructions=INSTRUCTIONS,
                  description="Evidence-grounded business data, document search and ML prediction tools",
                  on_list_tools=list_tools, on_call_tool=call_tool)


class _StderrJson(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"level": record.levelname, "logger": record.name, "event": record.getMessage(),
                           "data": getattr(record, "data", None)})


def main() -> None:
    ap = argparse.ArgumentParser(description="NexusAI MCP server")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    handler = logging.StreamHandler(sys.stderr)  # stdout belongs to the stdio transport
    handler.setFormatter(_StderrJson())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    backend = Backend(os.environ.get("NEXUS_API_URL", "http://localhost:8000"), os.environ.get("NEXUS_API_KEY", ""))
    server = build_server(backend)
    if a.transport == "stdio":
        import anyio
        from mcp.server.stdio import stdio_server

        async def run() -> None:
            async with stdio_server() as (read, write):
                await server.run(read, write, server.create_initialization_options())

        anyio.run(run)
    else:
        import uvicorn

        uvicorn.run(server.streamable_http_app(host="127.0.0.1"), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
