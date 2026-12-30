# Testing

## What exists

| Layer | Where | Count | What it covers |
|---|---|---|---|
| Backend unit | `backend/tests/unit` | 27 | data profiling and cleaning, ML pipelines (reproducibility, K-Means selection, PyTorch early stopping, weights-only loading), RAG chunking and extraction, attribution and citation checks, security primitives (hashing, JWT, key format, redaction, magic bytes), report rendering |
| Backend integration | `backend/tests/integration` | 62 | the full REST API against a temporary SQLite database: auth, keys, authorisation and isolation, datasets, documents and RAG, ML, tools and audit, agents (approvals, cancellation, planner fallback and reconciliation, restart recovery) |
| Protocol | `backend/tests/protocol` | 11 | MCP (in process and as a real stdio subprocess) and A2A (the bridge as a real subprocess) |
| Frontend | `frontend/src/**/*.test.tsx` | 22 | top navigation (sections, active state, About Us, mobile menu, admin-only items), sign-in and registration validation, the API client (token, error envelope, network errors, 401 handling), status labels, chart/table toggle, citation markers, error boundary |
| API smoke | `scripts/smoke_api.py` | 15 checks | every module once against any running backend, including a scoped-key denial and cross-user 404 |
| Browser flows | `scripts/ui_flows.py` | 4 flows | real browser, recorded to WebM: upload a CSV and see its profile; train two models from the ML Studio form; ask the agents to train, approve the step in the UI, and confirm through the API that the run completed; ask a cited question |
| UI check | `scripts/ui_check.py` | 21 screenshots | real browser (Edge via Playwright): sign-in, 8 pages at 1440px and 390px, 3 detail views and a live cited answer; fails on console errors or 5xx responses |
| Evaluation | `ml/training/rag_evaluate.py`, `rag_end_to_end.py`, `ml/tensorflow_demo/` | n/a | retrieval metrics, threshold calibration, end-to-end answers with the real LLM, the Keras demo |

The backend tests use a deterministic setup: the `rules` LLM, hashing embeddings and a temporary database. So they
need neither Ollama nor network access, and they finish in about 1.5 to 2.5 minutes. Behaviour with a real model
is checked by the evaluation scripts, the smoke test and the UI check run against Ollama. Those results are in
[evaluation.md](evaluation.md).

## Running

```bash
cd backend && ../.venv/Scripts/python -m pytest                 # 100 tests
../.venv/Scripts/python -m pytest --cov=app --cov-report=term   # coverage
../.venv/Scripts/python -m pytest -m "not protocol"               # skip the subprocess tests
cd .. && .venv/Scripts/ruff check backend/app backend/tests a2a_bridge mcp_server scripts ml/training ml/tensorflow_demo
cd backend && ../.venv/Scripts/mypy app
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
.venv/Scripts/python scripts/smoke_api.py --base http://127.0.0.1:8000
.venv/Scripts/python scripts/ui_check.py --out docs/screenshots   # needs the seeded demo account and Vite on :5173
```

## Last results (2026-12-23)

| Check | Result |
|---|---|
| pytest | 106 passed |
| coverage (pytest-cov, lines) | 90% overall; lowest: `llm/gateway.py` 59% (the Ollama and Anthropic paths run only in the real-LLM scripts), `agents/specialists.py` 68%, `services/accounts.py` 77% |
| ruff / mypy | clean / no issues in 65 files |
| Vitest | 28 passed |
| oxlint | 0 errors, 12 warnings (React `set-state-in-effect` and `only-export-components` hints) |
| `npm run build` | succeeds; the largest chunk is the charting library (about 126 kB gzip) |
| smoke test | passed on SQLite + Ollama, and on PostgreSQL in Docker through nginx |
| UI check | 21 screenshots, no console errors, no 5xx responses |
| browser flows | 4 of 4 passed; agent run completed after approval in the UI; recording in `docs/demo/` |

## Continuous integration

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) has four jobs:
* **backend:** ruff, mypy, pytest.
* **postgres:** a PostgreSQL 17 service; Alembic up, down and up; the API smoke test.
* **frontend:** lint, typecheck, Vitest, build.
* **docker:** builds both images.

**The workflow has not run on GitHub.** This repository has no remote yet, and the `gh` CLI is not installed. Each
step was run locally on Windows. The PostgreSQL steps ran inside the Docker stack rather than a GitHub service
container. The first run on GitHub may surface Linux-specific issues.

## Bugs found by these checks (and fixed)

* **Chroma client errors.** Five concurrent indexing jobs each created a Chroma client, and all of them failed. A
  shared lock-guarded client fixed it (`test_concurrent_indexing_jobs_share_one_chroma_client`).
* **Correct answers rejected.** llama3.2 answered correctly but without citation markers. Added attribution,
  later tightened after a test showed that invented details appended to a restated question were accepted.
* **K-Means outlier split.** K-Means selected a 20-customer outlier cluster
  (`test_kmeans_does_not_select_an_outlier_split`).
* **Bad LLM plans.** The LLM planner invented column names and produced a report-only plan
  (`test_guessed_focus_columns_are_ignored_with_warning`, `test_report_only_llm_plan_is_rejected_for_keyword_plan`,
  `test_llm_plan_gets_named_steps_it_omitted`).
* **Documents page crash.** The page crashed after every answer: an effect returned `scrollIntoView`'s Promise.
  Found only by the browser check.
* **Stuck jobs after restart.** Training and agent runs stayed "running" forever after a restart
  (`test_restart_closes_out_interrupted_runs_and_training`).
* **Startup failures.** A `.local` bootstrap email failed only at login (it now fails at startup), and the SQLite
  directory was missing on a fresh checkout.
