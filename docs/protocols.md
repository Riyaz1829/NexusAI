# MCP and A2A

Both protocol servers are thin adapters. They hold one scoped NexusAI API key and call the REST API, so the
backend enforces the same scopes, expiry, revocation, rate limits, audit logging and workspace isolation as it
does for the web UI. Create the key in **Profile → API keys**. It is shown once, and NexusAI stores only an
HMAC-SHA256 of it.

## MCP server (`mcp_server/`)

Built on the official MCP Python SDK (`mcp` 2.4, low-level `Server`).

| MCP | Backend |
|---|---|
| `tools/list` | `GET /api/v1/tools?mcp_only=true`, filtered to the tools the key's scopes allow. Input schemas come from the backend's Pydantic models |
| `tools/call` | `POST /api/v1/tools/{name}/invoke`. The backend re-validates the arguments, checks the scope, runs the tool and records a `ToolInvocation` with `source=mcp` |

Tools exposed: `list_datasets`, `retrieve_dataset_summary`, `analyse_dataset` (`datasets:read`); `search_documents`
(`rag:query`); `list_models` (`ml:read`); `predict_with_model` (`ml:predict`); `generate_report` (`reports:write`).
Tools that need human approval, such as training and dataset changes, are **not** exposed over MCP.

Run it:

```bash
# stdio (Claude Desktop, MCP Inspector)
NEXUS_API_URL=http://127.0.0.1:8000 NEXUS_API_KEY=nxs_... python -m mcp_server.server
# Streamable HTTP on 127.0.0.1:8765
NEXUS_API_URL=http://127.0.0.1:8000 NEXUS_API_KEY=nxs_... python -m mcp_server.server --transport http --port 8765
# example client: discovers the tools and calls a few of them
NEXUS_API_URL=http://127.0.0.1:8000 NEXUS_API_KEY=nxs_... python -m mcp_server.client_demo
```

Claude Desktop (`claude_desktop_config.json`). Use absolute paths, and put the key here, not in the repository:

```json
{
  "mcpServers": {
    "nexusai": {
      "command": "C:/path/to/NexusAI/.venv/Scripts/python.exe",
      "args": ["-m", "mcp_server.server"],
      "env": { "PYTHONPATH": "C:/path/to/NexusAI", "NEXUS_API_URL": "http://127.0.0.1:8000", "NEXUS_API_KEY": "nxs_..." }
    }
  }
}
```

**Verified:**
* `backend/tests/protocol/test_mcp.py` checks discovery and calls in-process, listing only permitted tools,
  failure with a revoked key, and a real stdio subprocess.
* `client_demo.py` was run against the live dev backend on 2026-12-23. It discovered 7 tools and called
  `list_datasets` and `analyse_dataset` on real data.
* **Not verified:** the Claude Desktop app itself was not used.

## A2A server (`a2a_bridge/`)

Built on `a2a-sdk` 1.4 (A2A protocol 1.0). It runs as a separate process.

| Endpoint | |
|---|---|
| `GET /.well-known/agent-card.json` | public Agent Card: skills (business analysis, document research, ML prediction, report), the API-key security scheme `nexusApiKey` (`X-API-Key` header), and both interfaces |
| `POST /a2a/jsonrpc` | JSON-RPC binding |
| `/a2a/rest/...` | HTTP+JSON binding |
| `GET /health` | liveness |

Everything except the card and `/health` needs a valid `nxs_` key with `agents:run`. A missing or invalid key gets
401; a key without that scope gets 403.

**How a task runs.** The message text becomes a NexusAI agent run with `source=a2a`. A `DataPart` such as
`{"nexus_context": {"dataset_id": 3}}`, or `metadata.nexus_context`, pins resources (dataset_id, document_ids,
model_id, task, target, report). The bridge polls the run and reports progress per completed step.

| NexusAI run | A2A task |
|---|---|
| completed / completed_with_errors | `completed`, with artifacts `answer` (Markdown) and `result` (run id, status, failed steps, warnings, citations, report links) |
| failed | `failed` |
| cancelled | `canceled` |
| awaiting_approval | `input-required`. Approval must happen in the NexusAI UI; an API key cannot approve. Send another message on the same task to resume |
| backend refused (validation, scope) | `rejected` |
| over `NEXUS_A2A_RUN_DEADLINE` (900 s) | backend run cancelled, task `failed` |

`tasks/cancel` cancels the backend run. Tasks are isolated per NexusAI workspace (the SDK task store's owner
resolver), so a key from another workspace gets "task not found". Task rows are mirrored in the `a2a_tasks` table.

Run it:

```bash
python -m a2a_bridge.server --port 8790 --backend http://127.0.0.1:8000 --public-url http://localhost:8790
NEXUS_API_KEY=nxs_... python -m a2a_bridge.client_demo --url http://127.0.0.1:8790 "What is the hotel limit in London?"
docker compose --profile a2a up      # the same, in Docker
```

**Verified:**
* `backend/tests/protocol/test_a2a.py` (7 tests, with the bridge as a real subprocess) covers the public card,
  401/403, a document task with verified citations, approval → input-required → human approval → resumed
  completion, cancel, workspace isolation, and refusal → rejected.
* On 2026-12-23 the bridge ran in Docker against the PostgreSQL stack and llama3.2. `client_demo` sent a
  question, and the task completed with a citation to page 2 of the travel policy.
