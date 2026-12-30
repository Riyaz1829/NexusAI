# Setup and configuration

## Requirements

| | Version used | Needed for |
|---|---|---|
| Python | 3.13 | backend, MCP, A2A, scripts |
| Node.js | 22 | frontend |
| Ollama + `llama3.2` | any recent | LLM narration, answers and planning (optional; use `NEXUS_LLM_PROVIDER=rules` without it) |
| Docker + Compose | 29 / v5 | the containerised stack (optional) |

## Local development

```bash
python -m venv .venv
.venv/Scripts/pip install --extra-index-url https://download.pytorch.org/whl/cpu -r backend/requirements.lock.txt
.venv/Scripts/pip install -r backend/requirements-dev.in      # pytest, ruff, mypy
cp .env.example .env
```

Edit `.env`. At minimum, set `NEXUS_SECRET_KEY` and `NEXUS_API_KEY_PEPPER` to long random values:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Then start the services:

```bash
ollama pull llama3.2                                              # optional
cd backend && ../.venv/Scripts/python -m uvicorn app.main:app --port 8000
cd frontend && npm install && npm run dev                         # http://localhost:5173, proxies /api to :8000
```

The API applies Alembic migrations at startup, and creates the bootstrap admin if `NEXUS_BOOTSTRAP_ADMIN_*` is set
and no admin exists yet. The embedding model, `all-MiniLM-L6-v2` (about 90 MB), is downloaded on first use.

**Paths.** `NEXUS_DATABASE_URL` and `NEXUS_DATA_DIR` are relative to the working directory. If you start the API
from `backend/`, either use absolute paths or accept that the data will live in `backend/var`.

### Demo data

```bash
.venv/Scripts/python ml/data/download_datasets.py    # Bank Marketing, California Housing, Online Retail II -> samples/datasets
.venv/Scripts/python scripts/seed_demo.py --dump var/demo_dump
```

`seed_demo.py` signs in as `demo.analyst@nexus.example`, registering the account if needed. The password comes
from `NEXUS_DEMO_PASSWORD`, or is generated once and stored in `var/demo_credentials.txt` (git-ignored). The script
then runs workflows A–E over the REST API:
* uploading, profiling, summarising and cleaning a dataset;
* indexing the five sample documents and asking questions;
* training three classifiers, two regressors and K-Means;
* an agent run and a report.

The API responses are saved for inspection.

## Docker Compose

```bash
cp .env.example .env    # set the secrets, NEXUS_POSTGRES_PASSWORD and the bootstrap admin
docker compose up --build              # db (PostgreSQL 17), backend :8000, frontend :8080
docker compose --profile a2a up -d     # also the A2A server on :8790
docker compose down                    # add -v to delete the database and file volumes
```

* **Ports.** All ports are bound to 127.0.0.1. The UI is at http://localhost:8080, and nginx proxies `/api` to the
  backend.
* **Backend image.** CPU PyTorch, a non-root user, and the embedding model baked in (`HF_HUB_OFFLINE=1`).
* **Volumes.** Data lives in the `appdata` volume, the database in `pgdata`.
* **Ollama.** Reached on the host through `host.docker.internal`. Override this with `NEXUS_DOCKER_OLLAMA_URL`.
* **Secrets.** These come only from `.env`. Compose refuses to start without `NEXUS_POSTGRES_PASSWORD`, and the
  backend refuses to start with `NEXUS_ENV=production` while the default secrets are in place.

Verified on 2026-12-23: both images built, the stack started healthy, and `scripts/smoke_api.py` passed through
nginx against PostgreSQL. Alembic upgrade, downgrade and upgrade were run on a scratch database. The A2A container
answered a cited question via `client_demo`.

## Environment reference

All variables use the `NEXUS_` prefix and are read from `.env` at the repository root or from the environment.

| Variable | Default | Meaning |
|---|---|---|
| `ENV` | `development` | `development`, `test` or `production` (production refuses default secrets) |
| `SECRET_KEY` | insecure dev value | JWT signing key (HS256) |
| `API_KEY_PEPPER` | insecure dev value | HMAC key for stored API-key hashes. Changing it invalidates every key |
| `ACCESS_TOKEN_MINUTES` | 60 | JWT lifetime |
| `DATABASE_URL` | `sqlite:///./var/nexus.sqlite3` | SQLAlchemy URL; `postgresql+psycopg://...` for PostgreSQL (`postgres://` and `postgresql://`, as hosts like Render give them, are converted) |
| `DATA_DIR` | `./var` | uploads, Chroma, models, reports |
| `MAX_UPLOAD_MB` | 20 | per-file upload limit |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON list or comma-separated |
| `LLM_PROVIDER` | `ollama` | `ollama`, `anthropic` or `rules` (no LLM, deterministic, labelled) |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `llama3.2` | |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | needs `ANTHROPIC_API_KEY`; implemented, **not verified** against the live API |
| `ANTHROPIC_MAX_TOKENS` | 16000 | output cap per Anthropic call (requests send no sampling parameters) |
| `LLM_TIMEOUT_SECONDS` | 120 | |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` | `sentence-transformers` / `all-MiniLM-L6-v2` | `hashing` is for tests only |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` / `RAG_TOP_K` | 800 / 120 / 5 | a calibration applies only to the model and chunking it was measured with |
| `RAG_DEFAULT_DISTANCE_THRESHOLD` | 0.55 | used only when `backend/app/rag/calibration.json` has no entry for the active configuration |
| `AGENT_MAX_STEPS` / `AGENT_STEP_TIMEOUT_SECONDS` | 8 / 120 | |
| `API_KEY_DEFAULT_DAYS` / `API_KEY_MAX_DAYS` | 90 / 365 | key expiry |
| `API_KEY_ROTATION_GRACE_HOURS` | 24 | the old key keeps working this long after a rotation |
| `API_KEY_DEFAULT_RATE_PER_MINUTE` | 60 | per-key limit |
| `RATE_LOGIN` / `RATE_UPLOAD` / `RATE_LLM` / `RATE_DEFAULT` | 10 / 30 / 30 / 300 per minute | per principal or IP, in memory |
| `RETENTION_AUDIT_DAYS` / `RETENTION_PAYLOAD_DAYS` / `RETENTION_IP_DAYS` | 90 / 30 / 30 | purged at startup and from Admin → Maintenance |
| `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` | unset | first admin; the email must be deliverable-format (`.local` is rejected at startup) |
| `RATE_PASSWORD_RESET` / `PASSWORD_RESET_PER_EMAIL` | 5 per minute / 3 | reset requests per IP; reset emails per address in any 15 minutes |
| `MAIL_BACKEND` | `file` | `file` writes reset emails to `<DATA_DIR>/mail_outbox/*.eml` (development); `smtp` sends them; `disabled` turns self-service reset off |
| `MAIL_FROM` | `NexusAI <no-reply@localhost>` | sender address |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_STARTTLS` | unset / 587 / unset / unset / true | used when `MAIL_BACKEND=smtp` |
| `PUBLIC_APP_URL` | `http://localhost:5173` | base of the link in reset emails (`http://localhost:8080` in Docker Compose) |
| `PASSWORD_RESET_MINUTES` | 30 | reset link lifetime |
| `POSTGRES_PASSWORD` | none | Docker Compose only |

Others: `ANTHROPIC_API_KEY` (no prefix). In the backend image: `PORT` (bind port, default 8000; Render sets it) and
`FORWARDED_ALLOW_IPS` (proxies trusted for client IPs, read by uvicorn). Frontend build: `VITE_API_URL` (API origin
when it differs from the page's; see [DEPLOYMENT.md](DEPLOYMENT.md)). For the protocol servers: `NEXUS_API_URL`, `NEXUS_API_KEY` (MCP);
`NEXUS_BACKEND_URL`, `NEXUS_A2A_HOST`, `NEXUS_A2A_PORT`, `NEXUS_A2A_PUBLIC_URL`, `NEXUS_A2A_RUN_DEADLINE` (A2A).

## Password reset in development

With the default `MAIL_BACKEND=file`, "Forgot password?" writes the email to `var/mail_outbox/` instead of sending
it. Open the newest `.eml` file in a text editor or mail client and follow the link. The folder is inside the
git-ignored data directory. Use `smtp` (or `disabled`) anywhere real users sign in.

## Recalibrating RAG on your documents

Edit `ml/data/rag_eval_set.json` with questions about your own documents, then run:

```bash
cd backend && ../.venv/Scripts/python ../ml/training/rag_evaluate.py --write
```

## Windows note

If `npm run typecheck` fails with `Executable not found: ...tsc.exe`, the TypeScript native binary was removed from
`node_modules`. This happened repeatedly in a folder synced by OneDrive. Run
`rm -rf frontend/node_modules/@typescript/typescript-win32-x64 && npm install` in `frontend/`, or keep the project
outside a synced folder.
