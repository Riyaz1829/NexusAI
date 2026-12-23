# Architecture (as built)

This describes the code as it is. The original plan and its reasoning are in
[01-requirements-and-architecture.md](01-requirements-and-architecture.md). Where the build differs from the plan,
the difference is listed at the end of this page and recorded in revision 3 of that document.

## System view

```
 Browser (React SPA) ──/api──► nginx (Docker) or Vite proxy (dev)
                                   │
 MCP client (Claude Desktop) ─► mcp_server ─┐  X-API-Key
 A2A client ──────────────────► a2a_bridge ─┤  X-API-Key, X-Nexus-Source
                                            ▼
                         FastAPI app (backend/app, one process)
   routers ─► services ─► data / rag / ml / agents ─► llm gateway ─► Ollama | Anthropic | rules
      │            │            │
      │            │            ├─► ChromaDB (persistent, var/chroma)  vectors only
      │            │            └─► files (var/uploads, var/models, var/reports)
      │            └─► SQLAlchemy ─► PostgreSQL (Docker) | SQLite (dev)   system of record
      └─► audit log, rate limiter (in memory), request IDs
```

* **One backend process** owns all state. The MCP server and the A2A bridge are separate processes that act as
  protocol adapters only. They authenticate with a scoped NexusAI API key and call the REST API, so the scopes,
  rate limits, audit log and workspace isolation are identical whichever way a request arrives.
* **PostgreSQL (or SQLite) is the system of record.** ChromaDB holds only vectors, keyed
  `document_id:index_version:chunk_index`. Every retrieval hit is re-validated against the database (ownership,
  document status, index version and chunk text hash) before it can be used as evidence.
* **Background work** (document indexing, model training, agent runs) runs on threads in the API process; there
  is no durable queue. At startup, work that was running when the process stopped is closed out: indexing and
  training are marked failed, and an interrupted re-index keeps the previous index. Agent runs that were planning
  or running are marked failed with an "interrupted" error. Runs waiting for approval are kept and resume when
  approved (`documents.recover_interrupted`, `maintenance.recover_interrupted_jobs`).

## Backend layout (`backend/app`)

| Package | Responsibility |
|---|---|
| `api/routers` | HTTP surface: `auth`, `datasets`, `documents`, `rag`, `ml`, `agents`, `reports`, `tools`, `api_keys`, `a2a_tasks`, `admin`, `system`. [api.md](api.md) lists every route with its scope |
| `api/deps.py` | resolves the caller (JWT or API key) to a `Principal` with `user_id`, `owner_id` (the workspace) and scopes; `require(scope)`, `require_admin`, `require_human` |
| `core` | settings (`pydantic-settings`, `NEXUS_` prefix), password and API-key hashing, JWT, rate limiting (`limits`, in memory), structured JSON logging with request IDs, redaction of secrets in logs, the error envelope |
| `db` | 19 SQLAlchemy entities, `ownership.py` (every query goes through `owned_select` / `get_owned`), session and engine. Alembic migration `0001` |
| `services` | use-case orchestration: accounts, audit, datasets, documents (indexing pipeline and reconcile), ml (train, predict, registry), reports, maintenance (bootstrap admin, retention purge), storage paths |
| `data` | CSV/XLSX reading with limits, profiling (types, missing values, IQR outliers, skew, correlations), versioned cleaning operations, JSON-safe conversion |
| `rag` | text extraction (pypdf, python-docx, md/txt), chunking (LangChain splitter, 800/120), embeddings (sentence-transformers, or hashing for tests), the Chroma vector store, retrieval and answering with citation verification and attribution, threshold calibration |
| `ml` | scikit-learn pipelines (ColumnTransformer with imputation, scaling and one-hot), the PyTorch MLP (manual loop, validation split, early stopping), K-Means with log1p and the cluster-share rule, metrics, artifacts with SHA-256 |
| `agents` | the tool registry (`tools.py`: typed Pydantic inputs, scope, approval flag, audit), four specialists (`specialists.py`), and the supervisor (planning, reconciliation, execution, approvals, synthesis) |
| `llm` | the provider gateway (Ollama, Anthropic, or rules) with structured output and tool calls; `grounding.py` checks that every number in generated text exists in the computed facts |

## Key flows

**Dataset summary.** Profiling computes every statistic with pandas. The LLM receives only those facts and writes
a narrative. `grounding.py` extracts each number from the narrative and matches it against the facts, so the UI
shows either "numbers verified" or the list of unverified numbers. With `rules`, a template narrative is used.

**Document question.**
1. Embed the question and query Chroma for `3 × top_k` hits.
2. Re-validate each hit: ownership, status, index version, text hash.
3. Keep the hits within the calibrated distance threshold (0.66 for MiniLM-L6 with 800/120 chunks). If none
   remain, the answer is **not found**.
4. Ask the LLM for structured output (`answerable`, `answer`, `cited_blocks`) over numbered blocks. The blocks are
   marked as untrusted data, which mitigates prompt injection.
5. Keep only citations that point at retrieved blocks. If the model cited nothing, attempt **attribution**: a block
   supports the answer only if every number in the answer appears in it, and the words the answer adds beyond
   the question are covered (a figure with at most one added word, such as a unit, is judged on its numbers).
   Attributed answers are labelled as such.
6. With zero valid citations, the answer is rejected and shown as not found.

**Agent run.**
1. The supervisor plans the run. The LLM planner uses function calling over the four specialists; otherwise the
   keyword planner is used.
2. LLM plans are reconciled. A report-only plan is rejected, and specialists the request explicitly names are
   added. Each change is written to the run notes.
3. Steps execute in order. Each specialist calls registered tools only. `train_model` and dataset-changing tools
   create an `ApprovalRequest` and pause the run, which can be resumed (approve) or skipped (reject).
4. Failed steps are recorded and named in the final answer.
5. The synthesis prompt receives only verified results. The report step builds Markdown and PDF output from those
   results.

**MCP.** `tools/list` maps to `GET /tools?mcp_only=true`, filtered to the key's scopes. `tools/call` maps to
`POST /tools/{name}/invoke`. Tools that need approval are not exposed over MCP.

**A2A.** A message becomes a NexusAI agent run (`source=a2a`), and the bridge maps run states onto task states:
completed, failed, canceled, rejected, and input-required for approvals. Approvals happen only in the NexusAI UI;
an API key cannot approve. Tasks are scoped per workspace through the SDK's owner resolver.

## Frontend (`frontend/src`)

React 19 with TypeScript, react-router, TanStack Query and Tailwind 4.

* **Navigation and layout.** A sticky top navigation (`TopNav.tsx`) has the logo; Overview, Data Intelligence,
  Documents, ML Studio, AI Agents and Reports; and About Us, notifications and the account menu. Below `lg` it
  collapses to a menu button. Pages are lazy-loaded inside an error boundary.
* **Design.** An "editorial ledger" look: paper and ink colours with a petrol accent, Newsreader for display text,
  IBM Plex for body text, rules and tables rather than card grids.
* **Charts.** Recharts and hand-built SVG matrices. Every chart has a table view. Series colours are validated for
  colour-vision deficiency. Status is always shown with an icon and a label.
* **API access.** `lib/api.ts` keeps the JWT in sessionStorage (not localStorage, never in a URL). Downloads use
  blob URLs, and errors are normalised from the API's error envelope.

## Differences from the Phase 1 plan

| Plan (revision 2) | As built | Why |
|---|---|---|
| `a2a/` folder | `a2a_bridge/` | `a2a` would shadow the `a2a-sdk` package's import name |
| Roles only | Roles map to capability scopes (`datasets:read`, `ml:train`, ...); API keys carry a subset | one permission model for UI, MCP and A2A |
| Viewer role (implicit workspace) | `users.viewer_of_id` attaches a viewer to an analyst's workspace | read-only sharing needed a concrete owner |
| Rate limiting (unspecified library) | `limits` with in-memory storage, keyed per principal or IP | decision 8 in §10 |
| RAG: reject uncited answers | plus backend **attribution** for uncited answers, labelled as such | the 3B local model usually omits markers; rejecting all of them lost correct answers |
| K-Means: choose k by silhouette | log1p on skewed non-negative features, then the best silhouette among k whose smallest cluster is at least 2% | plain silhouette chose a 20-customer outlier split (silhouette 0.929, not useful) |
| LLM plan used as returned | reconciled against keyword rules (report-only plans rejected, named specialists added) | llama3.2 produced a report-only plan |
| Background jobs resume after restart (unspecified) | interrupted training and agent runs are marked failed at startup; runs awaiting approval are kept | a restart left jobs stuck in "training" and "running" |
