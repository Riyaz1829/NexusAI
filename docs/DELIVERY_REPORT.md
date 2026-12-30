# NexusAI: delivery report

Date: 2026-12-23. Every result below came from a run on the development machine (Windows 11, Python 3.13, Node 22,
Ollama with llama3.2 3B, Docker 29). Nothing was run on GitHub or on a second machine; the sections below say where
that matters. Phase-by-phase status is in [PROGRESS.md](PROGRESS.md).

## Classification summary

| Component | Classification |
|---|---|
| Authentication, roles, scoped API keys, rate limits, audit | IMPLEMENTED AND TESTED |
| Password reset by email, show/hide password | IMPLEMENTED AND TESTED (file outbox; SMTP delivery not tested against a real mail server) |
| Data Intelligence (upload, profile, clean, versions, charts, grounded summary) | IMPLEMENTED AND TESTED |
| RAG document assistant | IMPLEMENTED AND TESTED |
| ML Studio (scikit-learn, PyTorch MLP, registry, prediction, comparison) | IMPLEMENTED AND TESTED |
| TensorFlow/Keras demo (standalone) | IMPLEMENTED AND TESTED |
| Agent orchestration (supervisor, four specialists, approvals) | IMPLEMENTED AND TESTED |
| MCP server (official SDK) | IMPLEMENTED AND TESTED. Not tried with MCP Inspector or the Claude Desktop app |
| A2A server and client (`a2a-sdk`) | IMPLEMENTED AND TESTED |
| Reports (Markdown, PDF) | IMPLEMENTED AND TESTED |
| React frontend | IMPLEMENTED AND TESTED |
| Ollama LLM provider | IMPLEMENTED AND TESTED (real llama3.2 runs) |
| Anthropic LLM provider | IMPLEMENTED BUT NOT TESTED (no API key was used) |
| Docker Compose stack with PostgreSQL | IMPLEMENTED AND TESTED (this machine only) |
| GitHub Actions CI | IMPLEMENTED BUT NOT TESTED. BLOCKED: no GitHub remote |
| About Me content | BLOCKED: needs the owner's verified details |
| Pre-commit hooks | NOT IMPLEMENTED |
| Cloud deployment | NOT IMPLEMENTED (any paid resource needs the owner's approval) |

## 1. Architecture implemented

A React single-page app talks to a FastAPI backend over REST with JWT sessions. The backend stores records in
SQLAlchemy (SQLite in development, PostgreSQL in Docker), vectors in ChromaDB, and files and model artifacts on
disk. It reaches LLMs through one gateway with Ollama, Anthropic and deterministic-rules providers.

All three entry points share one typed tool registry with the same scope checks, audit log and approval rules:

- the agent supervisor;
- the MCP server;
- the A2A server, which runs as a separate process.

See [architecture.md](architecture.md), including the table of differences from the Phase 1 plan.

## 2. Folder structure

```
backend/app/      api/routers, core (config, security), db (models), services, data, rag, ml, agents, llm, schemas
backend/alembic/  migrations 0001 (19 entities) and 0002 (password reset)
backend/tests/    unit/, integration/, protocol/ (MCP and A2A over real subprocesses)
frontend/src/     pages/, components/ (TopNav, charts, ui), lib/ (api, format), config/profile.ts, test/
mcp_server/       MCP server (stdio and Streamable HTTP) and client demo
a2a_bridge/       A2A server (JSON-RPC and HTTP+JSON) and client demo
ml/               data download, training and evaluation scripts, tensorflow_demo/, results/*.json
samples/          synthetic documents and dataset notes
scripts/          seed_demo, smoke_api, ui_check, ui_flows, gen_api_docs
docker/           backend and frontend Dockerfiles, nginx.conf;  docker-compose.yml at the root
docs/             this report, PROGRESS, architecture, setup, api, protocols, evaluation, security, testing
.github/workflows/ci.yml
```

## 3. Backend modules

The API has 73 operations in 17 groups ([api.md](api.md), generated from the code):

- authentication;
- users and admin;
- API keys;
- datasets;
- documents and chat;
- ML models;
- agents and approvals;
- reports;
- notifications;
- tasks;
- audit;
- system status.

On startup the backend runs any pending migrations. It also closes out training jobs and agent runs that a restart
interrupted. Runs waiting for approval are kept.

## 4. Frontend screens

- **Navigation:** a sticky top bar, with no sidebar.
  - Left: the logo.
  - Centre: Overview, Data Intelligence, Documents, ML Studio, AI Agents and Reports.
  - Right: About Us, Notifications and the profile menu.
  - It has an animated active underline, keyboard focus states and a mobile menu.
- **Screens:**
  - Sign in and register;
  - Overview;
  - dataset list and dataset workspace (profile, cleaning, versions, charts with table views, summary);
  - Documents (upload, index status, cited chat);
  - ML Studio (training form, registry, model detail, prediction, comparison);
  - AI Agents (request, plan, live steps, approvals, run history);
  - Reports;
  - About Us, with About Me and About Our Project;
  - Profile and API keys;
  - Admin;
  - Not found.
- **States:** every data view has loading, empty and error states, and an error boundary resets on navigation.

## 5. Database and migrations

The database has the 19 planned entities plus password reset tokens (added 2026-12-30). Migration `0001` creates the
19 entity tables and `alembic_version`; `0002` adds `password_reset_tokens` and `users.password_changed_at`.

Migration 0001 was verified on PostgreSQL 17 in Docker and on a scratch PostgreSQL database by running upgrade,
downgrade and upgrade again; each step exited with code 0. SQLite is used in development and in the tests. Migration 0002 was verified the same way on SQLite and on
a throwaway PostgreSQL 17 container, and `alembic check` finds no drift between the models and the migrations.

## 6. ML models

All models were trained on public datasets; the details are in [evaluation.md](evaluation.md).

**Bank Marketing.** The test set has 8,238 rows and 11.3% positives. Predicting the majority class alone reaches
0.887 accuracy, so F1 and ROC AUC are the measures that matter.

| Model | F1 | ROC AUC |
|---|---|---|
| Logistic regression | 0.332 | 0.801 |
| Random forest | 0.389 | 0.800 |
| PyTorch MLP | 0.317 | 0.806 |
| Keras MLP (TensorFlow 2.22, separate venv) | 0.351 | 0.805 |

**California Housing.** Linear regression reaches R² 0.576. Random forest reaches R² 0.806, with an MAE of 0.326
(in units of $100k).

**Online Retail RFM.** K-Means picks k=2, with a silhouette of 0.353 and clusters of 52% and 48%. An earlier version
with a silhouette of 0.929 split off 20 outlier customers. It stays in the registry with that explanation.

The registry stores:

- the algorithm and parameters;
- the metrics;
- the dataset version;
- the SHA-256 of each artifact, checked before loading.

## 7. RAG functionality

- **Ingestion:** PDF, DOCX, Markdown and text files are extracted and split into chunks of 800 characters with a
  120-character overlap, then embedded with MiniLM-L6-v2 and stored in ChromaDB.
- **Answers:** every citation is checked against the retrieved blocks. An answer with no citation is kept only when
  backend attribution supports it. If the retrieval distance is above the calibrated threshold of 0.66, the
  assistant says it found no answer.
- **Retrieval, on 40 labelled questions:** hit@1 0.90, hit@3 1.00, MRR 0.95.
- **End to end with llama3.2:**
  - 28 of 30 answerable questions were answered correctly with the right document cited.
  - All 10 unanswerable questions were declined.
  - Before the fixes made in this phase, the score was 22 of 30.

## 8. Agent orchestration

A supervisor plans with the LLM and falls back to keyword rules when that plan is invalid. A plan that only produces
a report is rejected, and any specialist the request names but the plan omits is added.

There are four specialists: data, documents, ML and report. They use typed tools only. Consequential steps, such as
training a model, wait for human approval in the UI. Runs can be cancelled.

Runs 5 to 8 (through the API) and run 10 (approved in the browser) completed with llama3.2. In practice llama3.2's own plans were often invalid, so the keyword
fallback was used.

## 9. MCP integration

The server uses the official `mcp` SDK (2.4) over stdio and Streamable HTTP. It offers 7 tools, filtered by the
scopes of the API key.

The protocol tests run a real stdio subprocess. A live demo against the development backend listed the tools and
called two of them; its temporary key was then revoked. The server was not tried with MCP Inspector or the Claude
Desktop app.

## 10. A2A integration

The A2A server uses `a2a-sdk` 1.4 (protocol spec 1.0) and runs as a separate process. It serves an agent card, and
JSON-RPC and HTTP+JSON transports.

Seven tests cover the completed, input-required (approval), canceled, rejected and failed paths. Against the Docker
stack, a client demo got a cited answer, quoting page 2 of the travel policy.

## 11. Security

- **Accounts:** bcrypt passwords and 60-minute HS256 JWT sessions. Roles map to capability scopes.
- **API keys:** stored as a peppered hash only, and each key carries a subset of scopes.
- **Workspaces:** another user's resource returns 404.
- **Uploads:** the file type is detected from its bytes; files over the size limit are rejected; stored names are
  random; every path is checked to stay inside the data root.
- **Abuse and audit:** rate limits, and an audit log of every tool call.
- **Prompt injection:** retrieved text is passed to the model as untrusted data.
- **Integrity:** model artifacts and vectors are checked against stored hashes before use.
- **Secrets:** read from `.env` only, which is git-ignored.

Each control and the test that covers it is listed in [security.md](security.md). No external security review was
done.

## 12. Testing results

| Suite | Result |
|---|---|
| Backend pytest (unit, integration, MCP and A2A protocol) | 106 passed; 90% line coverage |
| ruff and mypy | clean (mypy: 65 files) |
| Frontend: Vitest, typecheck, oxlint, build | 28 passed; typecheck clean; 0 lint errors (12 warnings); build succeeded |
| API smoke test, 15 checks | passed on SQLite and on PostgreSQL through nginx |
| Browser flows (Playwright with Edge, recorded) | 4 of 4 passed: upload, train from the form, agent approval, cited question |
| UI check | 8 pages at 1440px and 390px wide, plus 4 detail views: no console errors, no 5xx responses |

These checks found and fixed real bugs, listed in [testing.md](testing.md). Among them:

- a Documents-page crash after an answer;
- stuck jobs after a restart;
- a report-only agent plan;
- restated answers being rejected.

## 13. CI/CD results

`.github/workflows/ci.yml` defines four jobs:

- **backend:** lint, type checks and tests.
- **postgres:** migrations up, down and up again, then the smoke test.
- **frontend:** lint, typecheck, tests and build.
- **docker:** builds both images.

**It has never run.** The repository has no GitHub remote and the `gh` CLI is not installed. Each job's steps were
run by hand on this machine, with the results above. There is no CD pipeline.

## 14. Docker verification

`docker compose up --build` ran with fresh volumes. PostgreSQL, the backend and the nginx frontend all became healthy,
and the A2A service did too under the `a2a` profile. The smoke test passed through nginx on port 8080.

The status endpoint reported PostgreSQL, the sentence-transformers embedder, and Ollama reachable through
`host.docker.internal`. The backend image is 3.4 GB and the frontend image 96 MB. The stack was then removed with its
volumes.

## 15. Screenshots

These are real captures of the running app in Edge: 21 in [docs/screenshots/](screenshots/) and 4 flow screenshots in
[docs/demo/](demo/). The recorded walkthrough (`docs/demo/nexusai-walkthrough.webm`, 14 MB) is git-ignored.

| | |
|---|---|
| Overview | ![overview](screenshots/overview-desktop.png) |
| Dataset workspace | ![data](screenshots/data-workspace-desktop.png) |
| Cited answer | ![documents](screenshots/documents-answer-desktop.png) |
| Model detail | ![ml](screenshots/ml-model-desktop.png) |
| Agent approval | ![approval](demo/flow-3-approval.png) |
| About Us | ![about](screenshots/about-desktop.png) |
| Mobile navigation | ![mobile](screenshots/overview-mobile.png) |

## 16. Known limitations

- **LLM quality:** llama3.2 3B is small. Its narration is modest, it often omits citation markers (backend
  attribution covers some of these, labelled as such), and its agent plans are often invalid (the keyword fallback
  is used).
- **Attribution:** it checks terms and numbers, not meaning. In run 8, "refund window is 14 days" was accepted, but
  14 days is the refund processing time.
- **RAG calibration:** the threshold of 0.66 was calibrated on a synthetic corpus of 5 documents. At that threshold,
  50% of the unanswerable questions pass retrieval; the answer step declined all 10 of them.
- **Rate limits and jobs:** both are in process. There is no durable job queue, and jobs interrupted by a restart
  are marked failed.
- **Unverified integrations:** the Anthropic provider, MCP Inspector and the Claude Desktop app are untested.
- **Documents:** scanned PDFs are not OCR'd.
- **Backend image:** it installs development tools and is 3.4 GB.
- **Lint:** there are 12 oxlint warnings, and `ml/data` has 16 ruff findings (it is outside the CI lint paths).
- **Dev environment:** OneDrive repeatedly deleted the native TypeScript binary (`tsc.exe`); reinstalling the
  package restores it.

## 17. Remaining blockers (need the owner)

1. **Run CI:** create a GitHub repository and push the code, or install `gh`.
2. **About Me:** fill in `frontend/src/config/profile.ts` with verified details. Until then it shows "not provided".
3. **Anthropic provider (optional):** set an Anthropic API key to verify it.
4. **Demo video:** decide whether to publish the 14 MB recording or record a narrated one.
5. **Cloud deployment (optional):** approve any paid resource first.

## 18. Progress tracker

[PROGRESS.md](PROGRESS.md):

- **DONE:** phases 1, 3–10 and 12 (12 locally).
- **BLOCKED:** phase 2 (CI run; pre-commit hooks not added) and phase 11 (CI green).
- **IN PROGRESS:** phase 13 (About Me content, a narrated video and interview Q&A remain).

## 19. Commands to run locally

```bash
# Docker (PostgreSQL); set the secrets in .env first
cp .env.example .env
docker compose up --build                 # UI http://localhost:8080 · API docs http://localhost:8000/docs
docker compose --profile a2a up           # adds A2A on http://localhost:8790

# Local development (SQLite)
python -m venv .venv
.venv/Scripts/pip install --extra-index-url https://download.pytorch.org/whl/cpu -r backend/requirements.lock.txt
ollama pull llama3.2                      # optional; NEXUS_LLM_PROVIDER=rules runs without an LLM
cd backend && ../.venv/Scripts/python -m uvicorn app.main:app --port 8000
cd frontend && npm install && npm run dev # http://localhost:5173

# Demo data and checks
.venv/Scripts/python ml/data/download_datasets.py
.venv/Scripts/python scripts/seed_demo.py --dump var/demo_dump
cd backend && ../.venv/Scripts/python -m pytest
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
.venv/Scripts/python scripts/smoke_api.py --base http://127.0.0.1:8000
.venv/Scripts/python scripts/ui_check.py && .venv/Scripts/python scripts/ui_flows.py
```
