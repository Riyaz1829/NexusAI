# NexusAI — Phase 1: Requirements and Architecture

Status: **Revision 3** (2026-12-23). Revision 3 records the as-built changes (see §11).
This document was written as the plan before any code. It is kept as written; where the build differs, the
differences are listed in [architecture.md](architecture.md#differences-from-the-phase-1-plan).
The progress tracker ([PROGRESS.md](PROGRESS.md)) records what is actually built and tested.

---

## 1. Problem statement

Small and mid-sized businesses keep their knowledge in two places:

1. **Structured data**: CSV/Excel exports of sales, customers, marketing campaigns.
2. **Unstructured documents**: PDFs and text files such as annual reports, policies, contracts and product manuals.

Answering a real business question usually needs both. For example:

> "Which customer segments responded worst to our last campaign, what does our
> marketing policy say about re-targeting them, and what conversion rate should we
> expect if we contact them again?"

Today an analyst answers this by hand: open the spreadsheet in Excel, search the PDF,
run a model in a notebook, then paste everything into a report. It is slow, it is not
reproducible, and nothing records where each claim came from.

**NexusAI** is a single platform where a user can:

- upload and profile datasets,
- ask questions about documents and get **cited** answers (RAG),
- train, compare and use ML models,
- delegate multi-step questions to **specialised AI agents** coordinated by a supervisor,
- expose the same capabilities to external AI clients through **MCP** (tools) and
  **A2A** (agent-to-agent tasks).

The core engineering promise is **grounding**: every number comes from a computed
analysis or a model, every document claim comes with a source and page, and when
evidence is missing the system says so instead of inventing an answer.

---

## 2. Project scope

### 2.1 In scope (MVP that must work end to end)

| Module | Must-have capabilities |
|---|---|
| A. Data Intelligence | CSV/XLSX upload, preview, dtype detection, missing values, duplicates, descriptive stats, correlation, charts, cleaning ops (drop duplicates, impute, drop columns, type cast), LLM summary grounded in the computed profile |
| B. RAG Assistant | PDF/TXT/MD/DOCX upload, extraction with page numbers, cleaning, chunking with configurable size/overlap, local embeddings, ChromaDB storage, top-k retrieval, grounded answers with citations, explicit "not found" fallback, retrieval evaluation script |
| C. ML Engine | Classification, regression and clustering; Scikit-learn pipelines; PyTorch MLP; model comparison; metrics and confusion matrix; model registry; save/load; prediction API; separate TensorFlow/Keras demo |
| D. Agents | Data Analyst, Document Research, ML Prediction, Report and Supervisor agents with typed tools, structured outputs, step limits, timeouts and human approval for consequential actions |
| E. MCP | Real MCP server built with the official Python SDK, exposing the 5 required tools with input/output schemas, auth and logging; a client that discovers and calls them |
| F. A2A | Formal A2A protocol server and client using the official `a2a-sdk`, with Agent Cards, task lifecycle and error handling. Internal agent calls are documented separately as a custom in-process workflow |
| Platform | JWT auth, roles, validation, rate limiting, request logging, Pytest suite, Docker Compose, GitHub Actions CI, README and API docs |

### 2.2 Out of scope (deliberately)

- Multi-tenant organisations, billing, SSO/OAuth with Google.
- Real-time streaming data, distributed training, GPU clusters.
- Kubernetes or paid cloud infrastructure.
- Fine-tuning LLMs. We use prompting, tool calling and retrieval instead.
- Arbitrary code execution by agents. Agents can only call registered tools.

Keeping these out keeps the project finishable and the cloud bill at zero.

### 2.3 Success criteria

- Every API endpoint has at least one passing test.
- RAG evaluation reports hit@k and MRR on a labelled question set, plus the
  correct-refusal rate on unanswerable questions.
- ML evaluation reports test-set metrics for every model, with a fixed random seed.
- An external MCP client (MCP Inspector or Claude Desktop) can list and call the tools.
- A separate A2A client process can fetch the Agent Card, send a task and read its result.
- `docker compose up` starts the whole stack on a clean machine.

---

## 3. User roles

| Role | Who | Can do |
|---|---|---|
| **Admin** | Platform owner | Everything an Analyst can do on their own resources. Across users: manage users and roles, revoke API keys, read audit logs, list resource metadata and delete resources. Cannot read other users' content (§7.2) |
| **Analyst** | Main user | Upload datasets and documents, run analyses, train models, chat with agents, approve their own agents' consequential actions, generate reports |
| **Viewer** | Manager or stakeholder | Read dashboards, reports and model results. Cannot upload, train or run agents |
| **MCP client** (machine) | An AI assistant such as Claude Desktop | Calls MCP tools with an API key. Acts as the key's owner, limited to the key's scopes (§8.3) |
| **A2A peer agent** (machine) | Another agent system | Sends A2A tasks with an API key. Acts as the key's owner, limited to the key's scopes (§8.3) |

Why machine roles: MCP and A2A callers are not humans, so they get **scoped API keys**
instead of passwords. A key can be limited to specific tools and revoked independently.

---

## 4. Architecture

### 4.1 System diagram

```mermaid
flowchart LR
    subgraph Client
        UI[React + TypeScript + Tailwind<br/>Dashboard, Chat, Upload, Models, Agent Activity]
        MCPC[External MCP client<br/>MCP Inspector / Claude Desktop]
        A2AC[External A2A client agent]
    end

    subgraph Backend["FastAPI backend (Python)"]
        API[REST API layer<br/>auth, validation, rate limit, logging]
        SVC[Service layer<br/>data, rag, ml, reports]
        AG[Agent layer<br/>Supervisor + 4 specialist agents<br/>LangChain tool calling]
        LLM[LLM gateway<br/>provider-agnostic]
    end

    MCPS[MCP server<br/>official mcp SDK]
    A2AS[A2A server<br/>official a2a-sdk<br/>Agent Card + tasks]

    DB[(PostgreSQL<br/>SQLite in dev)]
    VDB[(ChromaDB<br/>vectors)]
    FS[(File storage<br/>uploads, models, reports)]
    EMB[Local embedding model<br/>sentence-transformers]
    LLMP[LLM provider<br/>Ollama local or hosted API]

    UI -->|HTTPS + JWT| API
    API --> SVC
    API --> AG
    AG -->|tools| SVC
    AG --> LLM --> LLMP
    SVC --> DB
    SVC --> VDB
    SVC --> FS
    SVC --> EMB

    MCPC -->|MCP stdio / HTTP| MCPS
    MCPS -->|REST + API key| API

    A2AC -->|A2A JSON-RPC| A2AS
    A2AS --> AG
    AG -.->|A2A client for remote agents| A2AS
```

### 4.2 Layered design and why

1. **API layer** (`backend/app/api`): HTTP only. Parses requests with Pydantic,
   enforces auth and rate limits, returns typed responses. No business logic.
   *Why:* routes stay thin, so the same logic is reusable by agents, MCP and tests.
2. **Service layer** (`backend/app/services`, `data`, `rag`, `ml`): pure Python
   functions and classes that do the real work. They know nothing about HTTP.
   *Why:* this is the single source of truth. A dataset analysis returns the same
   result whether a human, an agent or an MCP client asked for it.
3. **Agent layer** (`backend/app/agents`): LLM-driven planners that may only act
   through typed tools that wrap service functions.
   *Why:* the LLM decides *what* to call, deterministic code decides *how*.
   That is what makes agent output verifiable.
4. **Protocol adapters** (`mcp_server/`, `a2a/`): thin adapters that translate MCP
   tool calls and A2A tasks into service or agent calls.
   *Why:* protocols change. Keeping them at the edge means a spec change does not
   touch the core.
5. **Persistence**: relational DB for metadata and audit trail, ChromaDB for
   vectors, the filesystem for binary artefacts (uploads, model files, reports).
   *Why:* each store does what it is good at. Vectors in Postgres (pgvector) would
   also work, but ChromaDB is simpler to run locally and is what the role asks for.

### 4.3 Key request flows

**RAG question**

1. User asks a question in the chat.
2. The question is embedded with the active embedding model, the same one the
   searched collection was built with (§4.4).
3. ChromaDB returns the top-k chunks, filtered by the caller's `owner_id` and, if
   given, the selected documents.
4. Every hit is re-validated in PostgreSQL: ownership, `indexed` status, current
   index version and text hash (§8.2). Failing hits are dropped.
5. If no remaining hit is within the calibrated distance threshold, the system returns
   "I could not find this in your documents" without calling the LLM.
6. Otherwise the LLM gets numbered context blocks `[1]` to `[k]` and must answer in a
   structured format: `answer`, `cited_blocks[]`, `confidence`. It cannot supply
   document names or page numbers.
7. The backend maps each cited block to the chunk it retrieved, builds the citation
   from backend page metadata, and rejects invalid citations (§8.2).

**Supervisor agent run**

1. Supervisor receives the request and produces a typed `Plan` (list of steps,
   each naming one specialist agent and its input).
2. Steps run in order with a hard limit (default 8 tool calls, 60 s per step).
3. Any step marked consequential (train model, overwrite dataset, delete) creates
   an `ApprovalRequest` and pauses the run until the user approves or rejects.
4. Every step, tool call, input, output and error is stored, so the UI can show
   an activity timeline.
5. The Report agent only receives results that were produced by tools in this run.

**MCP tool call**

1. External client connects, calls `tools/list`, and sees each tool's JSON schema.
2. Client calls `tools/call` with arguments.
3. The MCP server validates them with Pydantic, calls the backend REST API with
   its scoped API key and the forwarded `X-Request-ID`, and returns structured
   content or a typed error.

**A2A task**

1. Peer fetches the Agent Card from `/.well-known/agent-card.json` to learn the
   agent's skills, endpoint and auth scheme.
2. Peer sends `message/send`. The server creates a Task (`submitted`), runs the
   agent (`working`), and finishes as `completed`, `failed`, `canceled`,
   `rejected` or `input-required`.
3. Peer polls with `tasks/get` or streams updates. Results come back as Artifacts.

### 4.4 Consistency between PostgreSQL and ChromaDB

The two stores cannot share one transaction, so the design makes one of them the
authority and the other a rebuildable copy.

**Source of truth.** PostgreSQL owns every fact: documents, chunk text, page numbers,
ownership and indexing status. ChromaDB is a derived search index. Anything in ChromaDB
can be deleted and rebuilt from PostgreSQL plus the stored file.

**What ChromaDB stores per vector.** The vector id plus metadata: `document_id`,
`owner_id`, `chunk_index`, `page_number`, `index_version` and `text_hash`.
`owner_id` is deliberately copied into ChromaDB so that the vector search itself is
filtered by user. It is a filter only. Authorisation is still decided by PostgreSQL (§8.2).

**Deterministic vector ids.** Each vector id is `{document_id}:{index_version}:{chunk_index}`.
Writing the same chunk twice overwrites instead of duplicating, so every indexing step
is safe to retry.

**Document status lifecycle.**

```
uploaded → extracting → embedding → indexed
              │             │
              └──────► failed ◄──┘        (retry → extracting)
indexed → deleting → (row removed)
indexed → reindexing → indexed
```

Only documents whose PostgreSQL status is `indexed` are returned by retrieval. Retrieval
re-checks this in PostgreSQL after every ChromaDB query, so a vector left behind by a
failure can never reach an answer.

**Indexing failures.**
1. Extraction and chunking write `DocumentChunk` rows in one database transaction.
2. Vectors are upserted to ChromaDB in batches.
3. Only after every batch succeeds is the status set to `indexed`.
4. On any error the status becomes `failed`, the error message is stored, and vectors
   for that `document_id` and `index_version` are deleted from ChromaDB.
5. A retry endpoint re-runs the whole pipeline. Deterministic ids make it idempotent.
6. Indexing runs in FastAPI background tasks. On startup, documents stuck in
   `extracting` or `embedding` are marked `failed` with the reason "interrupted",
   so the user can retry them.

**Deletion.**
1. Status is set to `deleting` first. From that moment retrieval ignores the document.
2. Vectors are deleted from ChromaDB by `document_id`.
3. Chunk rows, the stored file and the document row are deleted.
4. If step 2 or 3 fails, the document stays in `deleting` and the reconciliation
   command retries it. The user never sees it again either way.

**Re-indexing** (new chunk size, overlap or cleaning rules).
1. The document gets a new `index_version`. New chunks and vectors are written alongside
   the old ones.
2. When the new version is complete, `Document.index_version` is switched in one
   database update. Retrieval only accepts chunks with the current version.
3. Old chunks and vectors are then deleted.
   Search keeps working on the old version for the whole rebuild.

**Embedding model changes.** Vectors from different models are not comparable and may
have different dimensions. So:
- Each embedding model gets its own ChromaDB collection, named after the model and a
  version, for example `chunks__all-MiniLM-L6-v2__v1`.
- The active collection and its model name are configuration values. Each `Document`
  records the embedding model it was indexed with.
- A model change re-embeds every document into the new collection, then the
  distance threshold is recalibrated (§8.2), then the active collection is switched.
  The old collection is dropped afterwards.
- Queries are always embedded with the model of the collection being searched. A
  startup check refuses to run if the configured model and the collection disagree.

**Reconciliation command.** A CLI command compares PostgreSQL and ChromaDB:
it deletes vectors with no matching current chunk row, re-indexes chunks with no vector,
finishes documents stuck in `deleting`, and reports `text_hash` mismatches.
It runs at startup in report-only mode and on demand in fix mode.

---

## 5. Technology choices

| Concern | Choice | Why this, and what was rejected |
|---|---|---|
| Language | Python 3 (backend, ML), TypeScript (frontend) | Python owns the ML ecosystem. TS catches API-contract mistakes at compile time |
| Web framework | **FastAPI** + Pydantic v2 | Async, automatic OpenAPI docs, Pydantic validation shared with agent structured outputs. Flask lacks built-in validation; Django is heavier than needed |
| ORM | **SQLAlchemy 2.0** + **Alembic** | Parameterised queries prevent SQL injection by default. Alembic gives versioned migrations so SQLite→Postgres is painless |
| Database | SQLite (dev) → **PostgreSQL 16** (Docker) | Zero setup locally, production-grade in Docker |
| Auth | OAuth2 password flow with **JWT**, bcrypt hashes, scoped API keys | Standard, stateless, well supported by FastAPI |
| Rate limiting | `slowapi` | Simple per-route limits for login, upload and LLM endpoints |
| Data | **Pandas**, **NumPy**, `openpyxl`, **Matplotlib** | Required stack. Matplotlib renders charts for reports; the UI renders interactive charts itself |
| Classical ML | **Scikit-learn** Pipelines + ColumnTransformer | Preprocessing is saved inside the model, so training and inference cannot drift apart |
| Deep learning | **PyTorch** MLP for tabular data | Required. Shows a manual training loop, early stopping and `state_dict` persistence |
| TensorFlow | Separate **Keras** demo on the same dataset | Required as proof of experience, kept separate so the main app does not depend on two DL frameworks |
| LLM access | **LangChain** chat-model interface | One interface for several providers, plus tool calling and structured output |
| LLM provider | **Ollama** (free, local, e.g. a Llama or Qwen model) by default; optional hosted API (e.g. Anthropic Claude Haiku) via env var | Free development. Hosted model gives better tool calling for the demo. Tests use a deterministic fake model, clearly labelled as test-only |
| Embeddings | `sentence-transformers` `all-MiniLM-L6-v2` (local) | Free, fast on CPU, no data leaves the machine |
| Vector DB | **ChromaDB** (persistent, embedded) | Metadata filtering by user and document, no separate server needed in dev. FAISS lacks metadata filtering and persistence out of the box |
| PDF/DOCX parsing | `pypdf`, `python-docx` | Page-level text extraction gives page citations |
| Agents | LangChain tool-calling agents + our own Supervisor with typed `Plan` | Explicit control over step limits, approvals and logging. Rejected: fully autonomous frameworks, which hide the control flow we need to demonstrate |
| MCP | Official **`mcp` Python SDK** (FastMCP API), stdio + streamable HTTP | The official SDK is the reference implementation of the spec |
| A2A | Official **`a2a-sdk`** for Python | The task requires the formal protocol to be clearly identified. Exact SDK version and spec version are pinned and verified in Phase 9 |
| Frontend | **React + TypeScript + Vite + Tailwind**, Recharts, TanStack Query | Vite is fast and simple. Recharts for charts. TanStack Query handles API caching and loading states |
| Testing | **Pytest**, `httpx` TestClient, `pytest-cov`; Vitest for frontend | Fast, standard, CI-friendly |
| DevOps | Git, GitHub, **Docker Compose**, **GitHub Actions** | Reproducible local stack and automated tests on every push, all free |
| Secrets | `.env` + `pydantic-settings`, `.env.example` committed, `.env` git-ignored | Secrets never appear in code or Git history |

### 5.1 Datasets (public, documented, non-sensitive)

| Use | Dataset | Source / licence (verified again when downloaded in Phase 5) |
|---|---|---|
| Classification | Bank Marketing (term-deposit subscription) | UCI ML Repository, CC BY 4.0 |
| Regression | California Housing | StatLib, bundled with Scikit-learn |
| Clustering | Online Retail II (customer RFM segmentation) | UCI ML Repository, CC BY 4.0 |
| RAG documents | Public company annual reports (10-K) | SEC EDGAR, US public filings |

None of these contain names, emails or other direct personal identifiers.

### 5.2 Known risk to check in Phase 2

Your machine has **Python 3.13**. PyTorch, TensorFlow and ChromaDB must all have
wheels for it. If any does not, we will use Python 3.12 in the virtual environment
and in Docker. We will test this before writing any application code.

---

## 6. Repository structure (planned)

```
NexusAI/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routers (auth, datasets, documents, ml, agents, reports)
│   │   ├── core/           # config, security, logging, rate limiting
│   │   ├── db/             # SQLAlchemy models, session, Alembic migrations
│   │   ├── schemas/        # Pydantic request/response models
│   │   ├── services/       # orchestration of data, rag, ml, reports
│   │   ├── data/           # data-processing: profiling, cleaning, charts
│   │   ├── rag/            # extraction, chunking, embeddings, retrieval, generation
│   │   ├── ml/             # training, evaluation, registry, inference
│   │   ├── agents/         # supervisor, specialist agents, tools, approvals
│   │   ├── llm/            # provider-agnostic LLM gateway
│   │   └── main.py
│   ├── tests/              # unit + integration tests
│   └── pyproject.toml
├── ml/
│   ├── notebooks/          # exploratory work (not imported by the app)
│   ├── training/           # reproducible training scripts
│   └── tensorflow_demo/    # standalone Keras demonstration
├── mcp_server/             # MCP server + example client
├── a2a/                    # A2A server, Agent Cards, example client
├── frontend/               # React + TS + Tailwind (Vite)
├── docker/                 # Dockerfiles, compose overrides
├── docs/                   # architecture, API, evaluation results, interview prep
├── .github/workflows/      # CI
├── docker-compose.yml
├── .env.example
└── README.md
```

Why `ml/` is separate from `backend/app/ml/`: the backend package contains the code the
app *runs* (training service, inference). The top-level `ml/` folder holds research
notebooks and the TensorFlow demo, which the app never imports.

---

## 7. Database entities

The design has **19 entities**. Vectors live in ChromaDB (§4.4). Everything else lives in
the relational database.

### 7.1 Entity list

| # | Entity | Key fields | Purpose |
|---|---|---|---|
| 1 | **User** | id, email (unique), hashed_password, role (admin/analyst/viewer), is_active, created_at | Authentication and authorisation |
| 2 | **ApiKey** | id, owner_id → User, name, key_prefix (public lookup id), key_hash, scopes (JSON), rate_limit, expires_at, revoked_at, rotated_from_id → ApiKey, last_used_at, created_at | MCP / A2A machine access. The secret itself is never stored (§8.3) |
| 3 | **Dataset** | id, owner_id, name, original_filename, file_path, file_type, size_bytes, content_sha256, row_count, column_count, version, parent_dataset_id, created_at | An uploaded table. Cleaning creates a new version instead of overwriting |
| 4 | **DatasetProfile** | id, dataset_id, columns (JSON: dtype, missing, unique), stats (JSON), correlations (JSON), duplicate_count, llm_summary, created_at | Cached analysis results so agents reuse computed facts |
| 5 | **CleaningOperation** | id, dataset_id, operation, params (JSON), result_dataset_id, created_at | Reproducible record of every cleaning step |
| 6 | **Document** | id, owner_id, filename, file_path, mime_type, content_sha256, page_count, status (uploaded/extracting/embedding/indexed/failed/reindexing/deleting), index_version, embedding_model, chunk_size, chunk_overlap, error, created_at | An uploaded document and its indexing state |
| 7 | **DocumentChunk** | id, document_id, index_version, chunk_index, page_number, text, text_sha256, token_count, vector_id | Chunk text and the link to its vector. The authority for citations |
| 8 | **MLModel** | id, owner_id, name, version, task_type, algorithm, framework, artifact_path, artifact_sha256, status, and the reproducibility fields in §7.4 | Model registry |
| 9 | **ModelEvaluation** | id, model_id, metrics (JSON), confusion_matrix (JSON), split_info (JSON: seed, test_size, stratified), created_at | Stored evaluation for comparison |
| 10 | **Prediction** | id, model_id, requested_by → User, api_key_id, request_id, input (JSON), output (JSON), created_at | Audit trail of predictions |
| 11 | **ChatSession** | id, owner_id, title, created_at | A conversation thread |
| 12 | **ChatMessage** | id, session_id, role (user/assistant), content, citations (JSON, backend-built), request_id, created_at | One turn in a conversation |
| 13 | **AgentRun** | id, owner_id, session_id, request_id, request, plan (JSON), status, final_output (JSON), step_count, started_at, finished_at | One supervisor execution |
| 14 | **AgentStep** | id, run_id, agent_name, input (JSON), output (JSON), status, error, duration_ms | Activity timeline |
| 15 | **ToolInvocation** | id, run_id (nullable), actor_user_id → User, api_key_id, request_id, source (agent/mcp/a2a), tool_name, arguments (JSON, redacted), result (JSON, redacted), success, error, duration_ms, created_at | Unified log of every tool call from any channel |
| 16 | **ApprovalRequest** | id, run_id, action, details (JSON), status (pending/approved/rejected/expired), decided_by, decided_at | Human-in-the-loop gate |
| 17 | **A2ATask** | id (A2A task id), context_id, owner_id, api_key_id, run_id, request_id, agent_name, state, request_message (JSON), artifacts (JSON), error, created_at, updated_at | Persisted A2A task lifecycle |
| 18 | **Report** | id, owner_id, run_id, title, format (md/pdf), file_path, sources (JSON), created_at | Generated, downloadable reports |
| 19 | **AuditLog** | see §8.4 | Append-only security and request log |

### 7.2 Ownership, isolation and Admin exceptions

**Direct ownership.** These root entities carry an `owner_id` column:
User (owns itself), ApiKey, Dataset, Document, MLModel, ChatSession, AgentRun, A2ATask, Report.

**Inherited ownership.** These entities have no `owner_id`. Their owner is the owner of
their parent, and every query reaches them through a join on that parent:

| Entity | Owner resolved through |
|---|---|
| DatasetProfile, CleaningOperation | Dataset |
| DocumentChunk | Document |
| ModelEvaluation, Prediction | MLModel |
| ChatMessage | ChatSession |
| AgentStep, ApprovalRequest | AgentRun |
| ToolInvocation | AgentRun when `run_id` is set, otherwise `actor_user_id` (direct MCP calls) |

*Why inherit instead of copying `owner_id` everywhere:* a copied column can disagree with
its parent, and then one of the two checks is wrong. The only deliberate copy is
`owner_id` in ChromaDB metadata, which is a search filter and never the authorisation decision.

*Cross-parent links must agree.* Training a model checks that the dataset belongs to the
caller. A prediction checks the model. A chat session can only reference the caller's
documents. A cleaning operation's result dataset gets the same owner as its source.

**Cross-user isolation rules.**
1. All data access goes through repository functions that take the authenticated
   principal and apply the owner filter. Routes never build their own queries.
2. A resource that exists but belongs to someone else returns **404**, not 403, so ids
   cannot be probed.
3. Agents and tools get the principal from the request context, never from LLM
   arguments. An LLM cannot pass an `owner_id` or a different user's id.
4. API keys act as their owner and can never exceed the owner's role or the key's scopes.
   A Viewer's key can only have read scopes.
5. ChromaDB queries always include `owner_id` in the filter, and every hit is
   re-validated in PostgreSQL (§8.2).
6. File paths are never taken from users. Files are read only through the owning row.
7. Each resource type gets an automated test where user B tries to read, change and
   delete user A's resource and receives 404.

**Admin exceptions.** An Admin is an Analyst on their own resources. Across other users,
an Admin may only:

| Allowed across users | Not allowed across users |
|---|---|
| List, create, deactivate users and change roles | Read dataset contents, document text or chunks |
| List and revoke any API key (never see a secret) | Read chat messages, agent outputs or reports |
| Read audit logs and tool-invocation metadata | Run agents, predictions or RAG queries on others' data |
| List resource metadata (name, size, status, owner, dates) | Approve or reject another user's ApprovalRequest |
| Delete any resource, for moderation or incident response | Create API keys on another user's behalf |

Every cross-user Admin action writes an AuditLog entry with the target owner.
An Admin cannot demote or deactivate the last active Admin.

### 7.3 Entity-relationship diagram

```mermaid
erDiagram
    User ||--o{ ApiKey : owns
    User ||--o{ Dataset : owns
    User ||--o{ Document : owns
    User ||--o{ MLModel : owns
    User ||--o{ ChatSession : owns
    User ||--o{ AgentRun : owns
    User ||--o{ A2ATask : owns
    User ||--o{ Report : owns
    User ||--o{ Prediction : requests
    User ||--o{ ToolInvocation : "acts in"
    User ||--o{ AuditLog : "acts in"
    ApiKey |o--o{ ApiKey : "rotated from"
    ApiKey ||--o{ ToolInvocation : authenticates
    ApiKey ||--o{ A2ATask : authenticates
    ApiKey ||--o{ AuditLog : authenticates
    Dataset |o--o{ Dataset : "parent version"
    Dataset ||--o{ DatasetProfile : has
    Dataset ||--o{ CleaningOperation : "cleaned by"
    Dataset ||--o{ MLModel : "trains exact version"
    Document ||--o{ DocumentChunk : "split into"
    MLModel ||--o{ ModelEvaluation : "evaluated by"
    MLModel ||--o{ Prediction : produces
    ChatSession ||--o{ ChatMessage : contains
    ChatSession ||--o{ AgentRun : triggers
    AgentRun ||--o{ AgentStep : contains
    AgentRun ||--o{ ToolInvocation : logs
    AgentRun ||--o{ ApprovalRequest : "may need"
    AgentRun ||--o{ Report : produces
    A2ATask |o--o| AgentRun : "executed as"
```

### 7.4 Model registry requirements

A registered model must be reproducible and verifiable. Every `MLModel` row stores:

| Field | Content | Why |
|---|---|---|
| dataset_id, dataset_version, dataset_sha256 | The exact dataset version and its content hash | Cleaning creates new versions, so "trained on dataset 4" is not enough |
| target_column, task_type | e.g. `y`, classification | Defines the problem |
| feature_schema | JSON: ordered feature names, dtypes, allowed categories, numeric ranges seen in training, target classes | Prediction inputs are validated against it before inference |
| preprocessing | Description of the pipeline steps. The fitted pipeline itself is inside the artifact | Training and inference use identical transformations |
| random_seed | One seed used for split, model and PyTorch | Same inputs give the same metrics |
| split_config | test_size, stratification, validation split | Explains the reported metrics |
| hyperparameters | Full JSON of model parameters, plus epochs, batch size, learning rate and early stopping for PyTorch | Comparison and re-training |
| dependency_versions | Python, NumPy, Pandas, Scikit-learn, PyTorch versions at training time | Pickled models can break across library versions |
| code_version | Git commit hash of the training code | Ties the model to the exact code |
| artifact_path, artifact_sha256, artifact_size | Where the file is and its SHA-256 | Detects corruption or tampering |
| metrics_summary | Headline test metric, full metrics in ModelEvaluation | Fast comparison in the UI |

**Loading rules.**
- The SHA-256 is recomputed before every load. A mismatch refuses to load and marks the model `corrupted`.
- A dependency-version mismatch on a major or minor version logs a warning and is shown in the UI.
- Only artifacts produced by the training service are ever loaded. Uploading model files is not supported,
  because Joblib/pickle loading can execute code.
- PyTorch weights are saved as a `state_dict` and loaded with `weights_only=True`.
- Versions increase per model name. Old versions stay loadable until deleted.

---

## 8. Security and reliability plan

### 8.1 Threats and controls

| Threat | Control |
|---|---|
| Malicious or huge uploads | Extension **and** content-type check, magic-byte sniffing, size limit (default 20 MB), random server-side filenames, uploads stored outside any served directory |
| SQL injection | SQLAlchemy ORM with bound parameters only. No string-built SQL |
| Broken access control | Ownership model and isolation rules in §7.2, with cross-user tests for every resource type |
| Fabricated or leaked citations | Citation verification in §8.2 |
| Stolen or over-powered API keys | API key controls in §8.3 |
| Secret leakage | `pydantic-settings` reads `.env`; `.env` is git-ignored; CI uses GitHub Secrets; log redaction in §8.4 |
| Prompt injection from documents | Retrieved text is marked as untrusted data in prompts; agents can only call allow-listed tools; consequential tools need approval |
| Runaway agents | Max steps, per-step timeout, total token budget, cancellation |
| Abuse | Rate limits per IP on login and per user or key on uploads and LLM endpoints |
| Unsafe tool execution | No shell or eval tools. Every tool has a Pydantic input schema and a scope check |
| Unsafe model loading | Checksum verification and server-produced artifacts only (§7.4) |

### 8.2 RAG citation verification

The LLM is never trusted to say where a fact came from. It may only point at context
blocks the backend gave it. The backend then decides whether each pointer is valid.

1. **Backend-derived page metadata.** Page numbers are recorded by the extractor
   (pypdf page index, plus one) and stored on `DocumentChunk`. TXT and Markdown files have
   no pages, so their citations show the chunk position instead. The LLM output schema
   has no page or document-name fields. Any page number the LLM writes in its text is
   ignored. The citation shown to the user is built from the `DocumentChunk` row.
2. **Retrieved chunk verification.** For each request the backend keeps the exact list of
   chunk ids it placed in the prompt, numbered `[1]` to `[k]`. A citation is valid only if
   its number maps to a chunk in that list. The chunk must still exist in PostgreSQL
   with the current `index_version`, and its `text_sha256` must match the hash in ChromaDB.
3. **Document ownership validation.** The ChromaDB query filters by `owner_id`. Every hit
   is then re-checked in PostgreSQL: the document belongs to the caller, its status is
   `indexed`, and it is in the caller's selected document set if one was given. Hits that
   fail are dropped before the prompt is built and logged as an isolation warning.
4. **Distance threshold calibration.** Collections use cosine distance. The
   "evidence found" threshold is not guessed:
   - A labelled evaluation set has answerable questions with gold chunks and
     unanswerable questions with no support in the corpus.
   - A script sweeps thresholds and reports, for each one, answerable recall and correct
     refusal rate. The chosen threshold keeps answerable recall at or above 90% and
     maximises correct refusals. Both target numbers are configurable.
   - The threshold is stored with the embedding model name, chunk size, overlap and
     calibration date. It must be recalibrated when any of those change.
   - Phase 6 cannot be marked Done without a calibrated threshold and its reported numbers.
5. **Invalid citation rejection.**
   - Citations that fail step 2 or 3 are removed and logged with the request id.
   - If the answer is left with no valid citation, it is **not shown**. The user gets the
     standard "I could not find this in your documents" response instead.
   - If some citations are valid and some are not, the answer is shown with the valid
     ones and a visible verification warning.
   - The evaluation report counts how often each case happens.

**Limit, stated honestly.** These checks prove *where* cited text came from. They do not
prove the cited text supports the claim. Faithfulness is measured offline in the
evaluation set and reported separately.

### 8.3 API key security

| Requirement | Design |
|---|---|
| Secure generation | `secrets.token_urlsafe(32)` (256 bits from the OS random source). Format `nxs_<prefix>_<secret>`. The prefix is a random public id used to find the row |
| Hash-only storage | Only an HMAC-SHA256 of the secret is stored, keyed with a server-side pepper from `.env`. A fast hash is safe here because the secret has 256 bits of entropy, unlike a password. Comparison uses `hmac.compare_digest` |
| One-time display | The full key is returned once, in the create or rotate response, with `Cache-Control: no-store`. Afterwards only the prefix, name, scopes and dates are visible, to the owner and to Admins |
| Expiration | Required. Default 90 days, maximum 365 days. Expired keys fail with 401 |
| Revocation | Immediate. The owner or an Admin sets `revoked_at`. The next request with that key fails |
| Rotation | Creates a new key with the same scopes and links it through `rotated_from_id`. The old key keeps working for a grace period (default 24 hours) and is then revoked automatically |
| Per-key scope enforcement | Scopes are explicit and deny-by-default, for example `mcp:search_documents` or `a2a:document_research`. Each MCP tool and A2A skill checks its scope before running. Scopes cannot exceed the owner's role |
| Per-key rate limiting | Every key has its own limit (default 60 requests per minute), applied by `slowapi` keyed on the key id rather than the IP |
| Monitoring | `last_used_at` is updated. Creation, rotation, revocation and failed key authentication are written to AuditLog |
| Leak prevention | Keys are redacted from all logs (§8.4) and can never appear in a URL query string |

### 8.4 Audit logging

**Correlation ids.**
- A middleware reads `X-Request-ID`. A valid UUID from the client is accepted, otherwise a
  new UUID is generated. The id is returned in the response header.
- The id is stored in a context variable, so every log line, AuditLog row,
  ToolInvocation, AgentRun, ChatMessage, Prediction and A2ATask written during that
  request carries it.
- The MCP server and A2A client forward the id on calls to the backend. One id
  follows a request across processes.
- Application logs are structured JSON with `request_id`, `actor` and `event` fields.

**AuditLog fields.** id, request_id, event_type, actor_type (user/api_key/system),
actor_user_id, api_key_id, method, path, status_code, target_type, target_id,
target_owner_id, client_ip, user_agent, duration_ms, details (JSON, redacted), created_at.

**Events always audited.** Login success and failure, user and role changes, API key
create, rotate, revoke and failed use, approval decisions, every cross-user Admin action,
resource deletion, and every request that ends with 401, 403 or 429.

**Sensitive-data redaction.**
- Never logged: passwords, JWTs, API keys, the `Authorization` and `Cookie` headers,
  the bodies of authentication endpoints, uploaded file contents, document text.
- Structured payloads pass through a recursive redactor. Any key matching
  `password`, `token`, `secret`, `api_key`, `authorization` or `cookie` becomes `[REDACTED]`.
- String values are scanned for the `nxs_` key pattern and the JWT pattern.
- Tool arguments and results stored in ToolInvocation are truncated to 2 KB.
- Redaction has its own unit tests, including nested and malformed payloads.

**Retention.**

| Data | Kept for | Then |
|---|---|---|
| AuditLog rows | 90 days | Deleted |
| ToolInvocation and AgentStep payload fields | 30 days | Payloads set to null, metadata kept until 90 days |
| Application log files | 14 days | Rotated and deleted |
| client_ip in AuditLog | 30 days | Set to null |

Retention is enforced by a purge command that runs at startup and can be run on demand.
AuditLog is append-only: there is no update or delete endpoint, only the purge. Only Admins
can read it.

---

## 9. Phased implementation plan

Each phase ends with passing tests and an update to [PROGRESS.md](PROGRESS.md).

| Phase | Deliverable | Done when |
|---|---|---|
| 1 | Requirements and architecture (this document) | You approve it |
| 2 | Git repo, folder structure, Python venv, dependency check, `.env.example`, pre-commit, first CI workflow | `pytest` runs an empty suite in CI; all key libraries import on your Python version |
| 3 | FastAPI app, config, logging, SQLAlchemy models, Alembic, JWT auth, roles, rate limiting | Register/login/me endpoints tested, including failure cases |
| 4 | Dataset upload, validation, profiling, cleaning, charts, LLM summary | Upload → profile → clean → new version works via API and tests |
| 5 | Scikit-learn classification, regression, clustering; PyTorch MLP; registry; prediction API; TensorFlow demo | Metrics recorded on public datasets; save/load round-trip test passes |
| 6 | RAG ingestion, chunking, embeddings, ChromaDB, grounded answers, citations, evaluation | Evaluation script reports hit@k, MRR and refusal accuracy |
| 7 | Specialist agents, Supervisor, tools, approvals, limits, run logging | Multi-agent run works with real LLM and with fake LLM in tests |
| 8 | MCP server with 5 tools, auth, logging; MCP client demo | MCP Inspector lists and calls tools; automated MCP client test passes |
| 9 | A2A server and client with official SDK; Agent Cards; task lifecycle | Separate process completes an A2A task; failure and cancel paths tested |
| 10 | React frontend: auth, dashboard, upload, charts, chat, models, agent activity, approvals | All main flows usable in the browser against the real API |
| 11 | Integration tests, coverage, bug fixing, security review | CI green, coverage report published |
| 12 | Dockerfiles, Docker Compose with Postgres, optional free deployment | `docker compose up` works on a clean machine |
| 13 | README, screenshots, architecture and API docs, evaluation results, demo video, interview Q&A | Portfolio-ready repository |

---

## 10. Open design decisions

These need your answer, or confirmation of the proposed default, before the phase that
depends on them.

| # | Decision | Proposed default | Needed by |
|---|---|---|---|
| 1 | LLM provider | Ollama locally, optional hosted API by env var | Phase 4 |
| 2 | Deployment target | Docker Compose locally plus demo video | Phase 12 |
| 3 | GitHub repository | You create it, or log in the `gh` CLI | Phase 2 |
| 4 | Can Admins read other users' content? | No. Metadata, revoke and delete only (§7.2) | Phase 3 |
| 5 | Answer with some invalid citations | Show valid citations plus a warning. Zero valid means fallback (§8.2) | Phase 6 |
| 6 | Calibration targets | Answerable recall at least 90%, then maximise correct refusals | Phase 6 |
| 7 | API key expiry and rotation grace | 90 days default, 365 max, 24-hour grace | Phase 3 |
| 8 | Rate-limit storage | In-memory, single backend process. Multi-process limits would need Redis, which is a stack change | Phase 3 |
| 9 | Background job durability | FastAPI background tasks, with interrupted jobs marked failed at startup. A durable queue would be a stack change | Phase 6 |
| 10 | Retention periods and IP storage | Values in §8.4 | Phase 3 |
| 11 | Retention purge trigger | Startup plus on-demand command. No scheduler | Phase 3 |

---

## 11. Revision history

| Revision | Date | Change |
|---|---|---|
| 1 | 2026-12-23 | First draft |
| 2 | 2026-12-23 | Architecture review: 19 entities with separate ChatSession and ChatMessage, ownership and Admin rules (§7.2), model registry fields (§7.4), PostgreSQL–ChromaDB consistency (§4.4), citation verification (§8.2), API key security (§8.3), audit logging (§8.4), open decisions (§10) |
| 3 | 2026-12-23 | As built: the A2A service is the `a2a_bridge` package; API keys carry capability scopes; viewer access uses `viewer_of_id`; rate limits use the `limits` library in process; RAG answers also pass sentence-level attribution; the K-Means k is chosen with a minimum cluster share; LLM agent plans are reconciled with the keyword plan; interrupted jobs are closed out at startup. Details in architecture.md |
