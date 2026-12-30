# NexusAI: progress tracker

Statuses: **PLANNED** · **IN PROGRESS** · **IMPLEMENTED BUT NOT TESTED** · **DONE** (implemented *and* tested) ·
**BLOCKED** (needs something outside this machine or an owner decision). Last updated 2026-12-23.

| # | Phase | Status | Evidence / what is missing |
|---|---|---|---|
| 1 | Requirements and architecture | **DONE** | [01-requirements-and-architecture.md](01-requirements-and-architecture.md), revision 3 records the as-built changes; [architecture.md](architecture.md) |
| 2 | Environment and repository setup | **BLOCKED** (CI run only) | Done: git repo, venvs, pinned lock file, `.env.example`, CI workflow. Blocked: the workflow has never run on GitHub (no remote; `gh` not installed). Not done: pre-commit hooks (not added) |
| 3 | FastAPI backend and database | **DONE** | 19 planned entities plus password reset tokens; migration 0001 verified on SQLite and PostgreSQL 17 (up, down, up), migration 0002 on SQLite and PostgreSQL 17; JWT, roles, scopes, rate limits, audit, self-service password reset. Tests: `test_auth`, `test_authorization`, `test_api_keys`, `test_security` |
| 4 | Dataset upload and analysis | **DONE** | CSV/XLSX upload, profile, versioned cleaning, charts, LLM summary with number grounding (real llama3.2: "numbers verified"). `test_datasets`, `test_data`; browser flow 1 |
| 5 | ML training and inference (+ TensorFlow demo) | **DONE** | LR, RF, linear, K-Means, PyTorch MLP, registry, predict; Keras demo run in `.venv-tf` (TF 2.22.1). Metrics in [evaluation.md](evaluation.md). `test_ml_units`, `test_ml_api`; browser flow 2 |
| 6 | RAG document assistant | **DONE** | PDF/DOCX/MD/TXT, ChromaDB, verified citations and attribution, not-found handling; hit@1 0.90, MRR 0.95; calibrated threshold 0.66; end to end with llama3.2: 28/30 correct, 10/10 declined. `test_documents_rag`, `test_rag_units` |
| 7 | AI agent orchestration | **DONE** | Supervisor plus four specialists, typed tools, approvals, cancel, plan reconciliation, restart recovery; real llama3.2 runs completed; approval clicked in the browser (flow 3). `test_agents` (13) |
| 8 | MCP integration | **DONE** | Official SDK server (stdio and Streamable HTTP), 7 tools, scoped keys; SDK client over a real stdio subprocess in tests and against the live backend. *Not verified:* MCP Inspector and the Claude Desktop app |
| 9 | A2A integration | **DONE** | `a2a-sdk` 1.4 server as a separate process; card, JSON-RPC, HTTP+JSON; completed, input-required, canceled, rejected and failed paths tested (7 tests); verified in Docker with llama3.2 |
| 10 | React frontend | **DONE** | Top navigation with About Us (About Me and About Our Project); every page at desktop and mobile widths with no console errors; 4 write flows clicked in a real browser; 22 Vitest tests |
| 11 | Testing and debugging | **BLOCKED** (CI only) | 114 backend tests (90% line coverage), 30 frontend tests, smoke test on SQLite and PostgreSQL, browser checks; 9 real bugs found and fixed ([testing.md](testing.md)). Blocked: "CI green" needs a GitHub remote. No external security review |
| 12 | Dockerization and deployment | **DONE** (local) | `docker compose up --build` verified with fresh volumes: PostgreSQL, backend, nginx frontend, A2A; smoke test passed through nginx. No cloud deployment (paid resources need owner approval) |
| 13 | Documentation and demonstration | **IN PROGRESS** | Done: README, architecture, setup and environment, generated API reference, protocols, evaluation, security, testing, 21 screenshots, a recorded walkthrough (`docs/demo/`, WebM, git-ignored). Missing: About Me content (owner must supply it), narrated demo video, interview Q&A |

## Component classification

| Component | Status |
|---|---|
| Auth, roles, scoped API keys, rate limits, audit | IMPLEMENTED AND TESTED |
| Data Intelligence (upload, profile, clean, versions, charts, grounded summary) | IMPLEMENTED AND TESTED |
| RAG (extraction, chunking, ChromaDB, citations, attribution, calibration, evaluation) | IMPLEMENTED AND TESTED |
| ML (scikit-learn, PyTorch MLP, registry, predict, comparison) | IMPLEMENTED AND TESTED |
| TensorFlow/Keras demo | IMPLEMENTED AND TESTED (run once; standalone) |
| Agents (supervisor, specialists, tools, approvals) | IMPLEMENTED AND TESTED |
| MCP server and client | IMPLEMENTED AND TESTED (Inspector and Claude Desktop not tried) |
| A2A server and client | IMPLEMENTED AND TESTED |
| Reports (Markdown, PDF) | IMPLEMENTED AND TESTED |
| Frontend | IMPLEMENTED AND TESTED |
| Ollama provider | IMPLEMENTED AND TESTED (llama3.2, real runs) |
| Anthropic provider | IMPLEMENTED BUT NOT TESTED (no API key used) |
| Docker Compose with PostgreSQL | IMPLEMENTED AND TESTED (this machine) |
| GitHub Actions CI | IMPLEMENTED BUT NOT TESTED (BLOCKED: no remote) |
| Pre-commit hooks | NOT IMPLEMENTED |
| About Me content | BLOCKED: needs the owner's verified information |
| Cloud deployment | NOT IMPLEMENTED (needs approval for any paid resource) |

## Log

- 2026-12-23: Phase 1 draft (revision 1), then revision 2 after the architecture review.
- 2026-12-23: Backend foundation (FastAPI, 19 entities, auth, datasets, RAG, ML, agents), then MCP and A2A with protocol tests.
- 2026-12-23: React frontend; workflows A–E seeded with real data and llama3.2. Bugs found and fixed: concurrent Chroma clients, uncited answers, K-Means outlier split, invented focus columns, misleading synthesis.
- 2026-12-23: RAG calibration (threshold 0.66) and end-to-end evaluation; Docker plus PostgreSQL verified; CI workflow written; Keras demo.
- 2026-12-30: Deployment preparation for Render (API, PostgreSQL) and Vercel (frontend): `render.yaml`, `frontend/vercel.json`, `VITE_API_URL`, `$PORT` binding, hosted Postgres URLs, production guards, Anthropic request fixes, docs/DEPLOYMENT.md. Verified with a production-like container and a cross-origin browser test; **not deployed**.
- 2026-12-30: Password show/hide toggle on every password field; "Forgot password?" with emailed single-use links (migration 0002); password change and reset end older sessions. Verified in Edge end to end.
- 2026-12-23: Documents-page crash fixed (found by the browser check); LLM plan reconciliation; attribution tightened; restart recovery for training and agent runs; documentation set; browser flows recorded.
