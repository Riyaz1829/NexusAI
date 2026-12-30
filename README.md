# NexusAI

NexusAI is a self-hostable business-intelligence workspace. It brings together data analysis, document research,
machine learning and AI agents, and every answer can be traced back to the data or page it came from.

* **Data Intelligence.** Upload CSV or XLSX files and get a computed profile: types, missing values, outliers,
  correlations and charts. Cleaning operations are versioned, and an optional LLM summary is checked number by
  number against the computed statistics.
* **Documents.** Ask questions of PDF, DOCX, Markdown and TXT files using retrieval-augmented generation over
  ChromaDB. Every citation is checked against the retrieved passages; if nothing relevant is retrieved, the
  answer says so.
* **ML Studio.** Train and compare logistic regression, random forest, linear regression, K-Means and a
  PyTorch MLP on the same split. Each model gets an evaluation, lineage, a model registry entry and a predict form.
  A TensorFlow/Keras demonstration runs separately.
* **AI Agents.** A supervisor plans the work and hands it to four specialists (data analyst, document researcher,
  ML predictor and report writer), which act only through typed, permission-checked tools. Training and dataset
  changes wait for human approval.
* **Reports.** Markdown and PDF reports built from stored results, each listing its sources.
* **Protocols.** An MCP server built on the official Python SDK, and an Agent2Agent (A2A) server built on
  `a2a-sdk`, which runs as a separate process.
* **Security.** JWT sessions, roles (admin, analyst, viewer), scoped and expiring API keys stored only as keyed
  hashes, rate limits, per-workspace isolation, and an audit log with request IDs.

> Status: a working, tested local build. It is **not** production-hardened. Read
> [Known limitations](#known-limitations) and [docs/PROGRESS.md](docs/PROGRESS.md) before relying on it.

![Overview](docs/screenshots/overview-desktop.png)

## Quick start

### Option A: Docker Compose (PostgreSQL)

```bash
cp .env.example .env        # set NEXUS_SECRET_KEY, NEXUS_API_KEY_PEPPER, NEXUS_POSTGRES_PASSWORD,
                            # NEXUS_BOOTSTRAP_ADMIN_EMAIL/PASSWORD
docker compose up --build   # UI on http://localhost:8080, API on http://localhost:8000/docs
docker compose --profile a2a up   # adds the A2A server on http://localhost:8790
```

The LLM is Ollama running on the host (`ollama pull llama3.2`). Set `NEXUS_LLM_PROVIDER=rules` to run with no LLM;
narration and agent planning then fall back to deterministic rules, and the UI labels them that way.

### Option B: local development (SQLite)

Requirements: Python 3.13, Node 22, and Ollama (optional).

```bash
python -m venv .venv
.venv/Scripts/pip install --extra-index-url https://download.pytorch.org/whl/cpu -r backend/requirements.lock.txt
cp .env.example .env                     # then edit the secrets
cd backend && ../.venv/Scripts/python -m uvicorn app.main:app --port 8000   # runs migrations on start
cd frontend && npm install && npm run dev                                    # http://localhost:5173
```

(On Linux or macOS, use `.venv/bin/` in place of `.venv/Scripts/`.)

Demo data: `python ml/data/download_datasets.py` fetches the three public datasets. Then
`python scripts/seed_demo.py --dump var/demo_dump` runs workflows A–E through the REST API with a demo analyst
account. The password is generated and stored only in `var/demo_credentials.txt`, which is git-ignored.

## Repository layout

| Path | What it is |
|---|---|
| `backend/app` | FastAPI application: `api/` routers, `core/` config and security, `db/` models, `services/`, `data/`, `rag/`, `ml/`, `agents/`, `llm/` |
| `backend/tests` | pytest: unit, integration, and protocol tests (MCP and A2A subprocesses) |
| `frontend/` | React 19, TypeScript, Vite and Tailwind 4 app with Vitest tests |
| `mcp_server/` | MCP server (stdio or Streamable HTTP) over the backend tool registry |
| `a2a_bridge/` | A2A server (JSON-RPC and HTTP+JSON) and an example client |
| `ml/` | dataset download, RAG evaluation set and scripts, TensorFlow demo, results JSON |
| `samples/documents` | five synthetic documents for a fictional company, "Larkspur Home Goods Ltd" |
| `scripts/` | `seed_demo.py`, `smoke_api.py`, `ui_check.py` (screenshots), `ui_flows.py` (recorded browser flows), `gen_api_docs.py` |
| `docker/`, `docker-compose.yml` | images and compose stack |
| `docs/` | architecture, setup, API, protocols, evaluation, security, testing, progress |

## Measured results (real runs, 2026-12-23)

These come from the sample data and a single run each. The full tables and caveats are in
[docs/evaluation.md](docs/evaluation.md).

| Area | Result |
|---|---|
| Bank Marketing, classification (test set: 8,238 rows, 11.3% positive) | Random forest F1 0.389 / ROC AUC 0.800; logistic regression F1 0.332 / AUC 0.801; PyTorch MLP F1 0.317 / AUC 0.806; Keras MLP F1 0.351 / AUC 0.805 |
| California Housing, regression | Random forest R² 0.806 (MAE 0.326, in units of $100k); linear regression R² 0.576 |
| Online Retail RFM, clustering | K-Means k=2, silhouette 0.353, clusters of 52% and 48% |
| RAG retrieval (40 labelled questions) | hit@1 0.90, hit@3 1.00, MRR 0.95; calibrated distance threshold 0.66 |
| RAG end to end with llama3.2 | 28/30 answerable questions answered correctly with the right document cited; 10/10 unanswerable questions declined |

## Tests

| Suite | Command | Last result |
|---|---|---|
| Backend (unit, integration, MCP and A2A protocol) | `cd backend && ../.venv/Scripts/python -m pytest` | 114 passed, 90% line coverage |
| Backend static checks | `ruff check backend/app backend/tests a2a_bridge mcp_server scripts` and `cd backend && mypy app` | clean |
| Frontend | `cd frontend && npm run lint && npm run typecheck && npm test && npm run build` | 30 passed; lint warnings only |
| API smoke test (any running backend) | `python scripts/smoke_api.py --base http://127.0.0.1:8000` | passed on SQLite and on PostgreSQL (Docker) |
| Browser flows (Playwright with Edge, recorded) | `python scripts/ui_flows.py` | upload, train from the form, agent approval in the UI, cited question: passed, no console errors |
| UI check (Playwright with Edge) | `python scripts/ui_check.py` | 8 pages at 1440px and 390px plus sign-in, and 4 detail views: no console errors, no 5xx |

The GitHub Actions workflow is in [.github/workflows/ci.yml](.github/workflows/ci.yml). It has **not run on
GitHub yet**, because this repository has no remote; its steps were run locally. See [docs/testing.md](docs/testing.md).

## Documentation

[Architecture](docs/architecture.md) · [Setup and configuration](docs/setup.md) · [REST API](docs/api.md) ·
[MCP and A2A](docs/protocols.md) · [Evaluation](docs/evaluation.md) · [Security](docs/security.md) ·
[Testing](docs/testing.md) · [Phase 1 requirements](docs/01-requirements-and-architecture.md) ·
[Progress](docs/PROGRESS.md) · [Delivery report](docs/DELIVERY_REPORT.md) · [Deployment (Render + Vercel)](docs/DEPLOYMENT.md)

## Known limitations

* The default local model, Llama 3.2 3B, is small. Its narration is modest, and it often omits citation markers.
  The backend then attributes sources only where every number and most of the terms appear in the passage, and
  labels those answers as attributed.
* The RAG threshold was calibrated on a 5-document synthetic corpus. Re-run `ml/training/rag_evaluate.py` on your
  own documents before relying on it.
* Rate limits are held in memory per process, and background jobs run in threads with no durable queue. Jobs
  interrupted by a restart are marked failed at startup.
* Scanned PDFs are not OCR'd.
* The Anthropic provider is implemented but has not been verified against the live API (no key was used).
* The backend image installs the full lock file, which includes the dev tools.
